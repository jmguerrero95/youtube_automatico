"""Máquina de estados y orquestación completa del pipeline."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ..config import Settings
from ..models import (
    Asset,
    Project,
    ProjectStatus,
    Scene,
    SceneKind,
    SceneStatus,
    utcnow,
)
from ..providers.base import (
    ImageProvider,
    ImageProviderError,
    ProviderError,
    ProviderQuotaError,
    TTSProviderError,
)
from ..schemas import format_duration
from ..utils.media import (
    MediaProcessError,
    create_silence_audio,
    probe_duration,
)
from ..services.events import EventBus
from ..services.provider_factory import build_pipeline_deps
from ..services.settings_service import EffectiveConfig, load_effective_config
from ..services.storage import Storage
from ..services.usage_tracker import UsageTracker
from . import image_processor
from .deps import PipelineDeps
from .script_parser import ParsedScript, parse_script, script_hash
from .subtitles import (
    build_timestamps,
    merge_srt_files,
    seconds_to_youtube_timestamp,
    text_to_srt,
)

logger = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    """Error base del orquestador."""


class PipelineValidationError(PipelineError):
    """El guion no puede procesarse."""


class PipelinePaused(PipelineError):
    """Pausa solicitada por el usuario."""


class PipelineCancelled(PipelineError):
    """Cancelación solicitada por el usuario."""


class PipelineBusyError(PipelineError):
    """Ya existe un render pesado en curso."""


def requires_quota_precheck(provider: ImageProvider) -> bool:
    """Indica si debe validarse la cuota antes de pedir una imagen.

    Cuando el proveedor tiene un respaldo gratuito (Pollinations), el
    agotamiento de Cloudflare no debe bloquear la generación: se deja que el
    proveedor principal falle y el respaldo tome el relevo.

    Args:
        provider: Proveedor de imágenes efectivo.

    Returns:
        ``True`` solo si no existe un respaldo sin coste.
    """

    if getattr(provider, "neuron_cost", 0) <= 0:
        return False
    fallback = getattr(provider, "fallback", None)
    return fallback is None or getattr(fallback, "neuron_cost", 0) > 0


class Orchestrator:
    """Ejecuta el pipeline completo con caché y reanudación."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        events: EventBus,
        storage: Storage,
        usage: UsageTracker,
        *,
        deps: PipelineDeps | None = None,
        deps_factory: Callable[[Session], PipelineDeps] | None = None,
    ) -> None:
        """Inicializa el orquestador.

        Args:
            session_factory: Fábrica de sesiones SQLAlchemy.
            settings: Configuración global.
            events: Bus de eventos.
            storage: Rutas persistentes.
            usage: Control de cuota.
            deps: Dependencias estáticas inyectables (pruebas).
            deps_factory: Fábrica alternativa de dependencias.
        """

        self.session_factory = session_factory
        self.settings = settings
        self.events = events
        self.storage = storage
        self.usage = usage
        self._deps_override = deps
        self._deps_factory = deps_factory
        self._lock = asyncio.Lock()

    @property
    def busy(self) -> bool:
        """Indica si hay un pipeline pesado en ejecución."""

        return self._lock.locked()

    async def ensure_default_parchment(self) -> Path:
        """Genera el pergamino integrado si aún no existe."""

        path = self.settings.default_parchment_path
        if not path.exists() or path.stat().st_size == 0:
            await asyncio.to_thread(image_processor.save_parchment, path)
        return path

    def _get_deps(self, db: Session) -> PipelineDeps:
        """Construye las dependencias de ejecución."""

        if self._deps_override is not None:
            return self._deps_override
        if self._deps_factory is not None:
            return self._deps_factory(db)
        return build_pipeline_deps(
            db,
            self.settings,
            on_cloudflare_image=self._record_cloudflare_image,
        )

    def _record_cloudflare_image(self) -> None:
        """Persiste el consumo de una imagen de Cloudflare en otra sesión."""

        session = self.session_factory()
        try:
            self.usage.record(session, 1)
            session.commit()
        except Exception:  # pragma: no cover - no debe tumbar el render
            logger.exception("No se pudo registrar el consumo de Cloudflare")
            session.rollback()
        finally:
            session.close()

    def _load_project(self, db: Session, project_id: str) -> Project:
        """Carga un proyecto o lanza un error controlado."""

        project = db.get(Project, project_id)
        if project is None:
            raise PipelineError(f"Proyecto no encontrado: {project_id}")
        return project

    def _scenes(self, db: Session, project_id: str) -> list[Scene]:
        """Carga las escenas ordenadas por índice."""

        return list(
            db.scalars(
                select(Scene)
                .where(Scene.project_id == project_id)
                .order_by(Scene.index)
            ).all()
        )

    async def _log(
        self,
        project_id: str,
        message: str,
        *,
        level: str = "info",
        scene: int | None = None,
    ) -> None:
        """Registra y difunde una línea de log."""

        await self.events.log(project_id, message, level=level, scene=scene)

    async def _publish_project(self, project: Project) -> None:
        """Difunde el estado resumido de un proyecto."""

        await self.events.project_event(
            project.id,
            status=project.status.value,
            progress=round(project.progress, 2),
            current_stage=project.current_stage,
            error_message=project.error_message,
            duration_seconds=project.duration_seconds,
        )

    async def _progress(
        self,
        db: Session,
        project: Project,
        *,
        status: ProjectStatus | None = None,
        stage: str,
        progress: float,
        log_message: str | None = None,
    ) -> None:
        """Actualiza estado/progreso y publica el evento."""

        if status is not None:
            project.status = status
        project.current_stage = stage
        project.progress = max(0.0, min(100.0, progress))
        project.updated_at = utcnow()
        db.add(project)
        db.commit()
        await self._publish_project(project)
        if log_message:
            await self._log(project.id, log_message)

    def _check_control(self, db: Session, project: Project) -> None:
        """Comprueba pausa/cancelación entre unidades de trabajo."""

        db.refresh(project)
        if project.cancel_requested:
            raise PipelineCancelled("Cancelación solicitada por el usuario")
        if project.is_paused:
            raise PipelinePaused("Pausa solicitada por el usuario")

    async def process(self, project_id: str) -> None:
        """Ejecuta el pipeline completo reutilizando caché.

        Args:
            project_id: UUID del proyecto.

        Raises:
            PipelineBusyError: Si ya hay otro render en curso.
            PipelineError: Ante fallos de validación o medios.
        """

        if self._lock.locked():
            raise PipelineBusyError("Ya hay un proyecto procesándose")
        async with self._lock:
            db = self.session_factory()
            deps: PipelineDeps | None = None
            try:
                project = self._load_project(db, project_id)
                if project.status == ProjectStatus.CANCELLED:
                    return
                project.error_message = None
                project.started_at = project.started_at or utcnow()
                project.completed_at = None
                project.status = ProjectStatus.GENERATING_AUDIO
                project.current_stage = "Preparando guion"
                project.progress = 1.0
                db.commit()
                await self._publish_project(project)
                await self._log(project.id, "Pipeline iniciado")

                parsed = await self._ensure_scenes(db, project)
                deps = self._get_deps(db)
                await self._stage_audio(db, project, parsed, deps)
                has_images = await self._stage_images(db, project, deps)
                if not has_images:
                    return
                await self._stage_render(db, project, deps, parsed)
            except PipelinePaused:
                db.rollback()
                project = db.get(Project, project_id)
                if project is not None:
                    project.status = ProjectStatus.PAUSED
                    project.current_stage = "Pausado"
                    db.commit()
                    await self._log(project.id, "Pipeline pausado", level="warning")
                    await self._publish_project(project)
            except PipelineCancelled:
                db.rollback()
                project = db.get(Project, project_id)
                if project is not None:
                    project.status = ProjectStatus.CANCELLED
                    project.current_stage = "Cancelado"
                    db.commit()
                    await self._log(project.id, "Pipeline cancelado", level="warning")
                    await self._publish_project(project)
            except Exception as exc:
                db.rollback()
                logger.exception("Fallo del pipeline %s", project_id)
                project = db.get(Project, project_id)
                if project is not None:
                    project.status = ProjectStatus.ERROR
                    project.error_message = str(exc)
                    project.current_stage = "Error"
                    db.commit()
                    await self._log(
                        project.id,
                        f"Error: {exc}",
                        level="error",
                    )
                    await self._publish_project(project)
                raise
            finally:
                if deps is not None:
                    try:
                        await deps.aclose()
                    except Exception:  # pragma: no cover - cierre best effort
                        logger.exception("Error cerrando proveedores")
                db.close()

    async def _ensure_scenes(self, db: Session, project: Project) -> ParsedScript:
        """Crea o sincroniza las escenas a partir del guion."""

        parsed = parse_script(
            project.script_text,
            words_per_minute=self.settings.word_rate_per_minute,
            quote_duration=self.settings.quote_silent_duration,
            neurons_per_image=self.settings.neurons_per_image,
            minimum_duration=self.settings.minimum_video_seconds,
        )
        if parsed.errors:
            raise PipelineValidationError("; ".join(parsed.errors))
        new_hash = script_hash(project.script_text)
        existing = self._scenes(db, project.id)
        rebuild = (
            new_hash != project.script_hash
            or len(existing) != len(parsed.scenes)
            or any(scene.index != parsed_scene.index for scene, parsed_scene in zip(existing, parsed.scenes, strict=False))
        )
        if rebuild:
            for scene in existing:
                db.delete(scene)
            db.flush()
            for parsed_scene in parsed.scenes:
                scene = Scene(
                    project_id=project.id,
                    index=parsed_scene.index,
                    kind=SceneKind(parsed_scene.kind),
                    text=parsed_scene.text,
                    prompt=parsed_scene.prompt,
                    chapter_title=parsed_scene.chapter_title,
                    quote_text=parsed_scene.quote_text,
                    quote_reference=parsed_scene.quote_reference,
                    is_short=parsed_scene.is_short,
                )
                db.add(scene)
            project.review_approved = False
        else:
            for scene, parsed_scene in zip(existing, parsed.scenes, strict=True):
                scene.chapter_title = parsed_scene.chapter_title
                scene.quote_text = parsed_scene.quote_text
                scene.quote_reference = parsed_scene.quote_reference
                scene.is_short = parsed_scene.is_short
                if scene.kind == SceneKind.NORMAL and not scene.prompt:
                    scene.prompt = parsed_scene.prompt
        project.script_hash = new_hash
        project.estimated_duration_seconds = parsed.estimated_duration_seconds
        project.chapters_json = json.dumps(
            [
                {
                    "title": chapter.title,
                    "scene_index": chapter.scene_index,
                    "seconds": 0.0,
                    "timestamp": "00:00",
                }
                for chapter in parsed.chapters
            ],
            ensure_ascii=False,
        )
        db.commit()
        return parsed

    def _audio_key(self, project: Project, scene: Scene) -> str:
        """Hash de caché de audio y subtítulos."""

        payload = "|".join(
            [
                project.voice,
                project.voice_rate,
                scene.kind.value,
                scene.text,
                scene.quote_text or "",
                scene.quote_reference or "",
                "silent" if scene.kind == SceneKind.QUOTE and not scene.text else "voice",
            ]
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    async def _stage_audio(
        self,
        db: Session,
        project: Project,
        parsed: ParsedScript,
        deps: PipelineDeps,
    ) -> None:
        """Genera o reutiliza audios, SRT y capítulos."""

        await self._progress(
            db,
            project,
            status=ProjectStatus.GENERATING_AUDIO,
            stage="Generando voz y subtítulos",
            progress=3,
            log_message="Fase A: audio y duraciones",
        )
        scenes = self._scenes(db, project.id)
        layout = self.storage.ensure_project_layout(project.id)
        total = max(1, len(scenes))
        for position, scene in enumerate(scenes, start=1):
            self._check_control(db, project)
            key = self._audio_key(project, scene)
            mp3_path = Path(
                scene.audio_path
                or self.storage.scene_audio_path(project.id, scene.index)
            )
            srt_path = Path(
                scene.srt_path
                or self.storage.scene_srt_path(project.id, scene.index)
            )
            cache_ok = (
                scene.audio_hash == key
                and mp3_path.exists()
                and mp3_path.stat().st_size > 0
                and srt_path.exists()
                and (scene.duration_seconds or 0) > 0
            )
            if cache_ok:
                await self._log(
                    project.id,
                    f"Escena {scene.index:02d}: audio en caché",
                    scene=scene.index,
                )
            else:
                await self._log(
                    project.id,
                    f"Escena {scene.index:02d}: generando audio"
                    + (" (cita silenciosa)" if scene.kind == SceneKind.QUOTE and not scene.text else ""),
                    scene=scene.index,
                )
                if scene.kind == SceneKind.QUOTE and not scene.text.strip():
                    duration = self.settings.quote_silent_duration
                    await create_silence_audio(
                        mp3_path, duration, self.settings.ffmpeg_bin
                    )
                    quote_line = scene.quote_text or ""
                    if scene.quote_reference:
                        quote_line = f"{quote_line} — {scene.quote_reference}"
                    text_to_srt(quote_line, duration, srt_path)
                    scene.duration_seconds = duration
                else:
                    tmp_mp3 = layout["tmp"] / f"tts_{scene.index:03d}.mp3"
                    tmp_srt = layout["tmp"] / f"tts_{scene.index:03d}.srt"
                    try:
                        await deps.tts.synthesize(
                            scene.text,
                            project.voice,
                            project.voice_rate,
                            tmp_mp3,
                            tmp_srt,
                        )
                    except (TTSProviderError, ProviderError) as exc:
                        raise PipelineError(
                            f"TTS falló en la escena {scene.index}: {exc}"
                        ) from exc
                    mp3_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(tmp_mp3), str(mp3_path))
                    shutil.move(str(tmp_srt), str(srt_path))
                    scene.duration_seconds = await probe_duration(
                        mp3_path, self.settings.ffprobe_bin
                    )
                scene.audio_hash = key
                scene.audio_path = str(mp3_path)
                scene.srt_path = str(srt_path)
                scene.status = SceneStatus.AUDIO_READY
                scene.error_message = None
                self._invalidate_animation(scene)
                db.add(scene)
                db.commit()
            if scene.status == SceneStatus.PENDING:
                scene.status = SceneStatus.AUDIO_READY
                db.add(scene)
                db.commit()
            progress = 3 + 20 * position / total
            await self._progress(
                db,
                project,
                stage=f"Audio {position}/{total}",
                progress=progress,
            )

        scenes = self._scenes(db, project.id)
        offsets: list[float] = []
        cursor = 0.0
        entries: list[tuple[Path, float]] = []
        for scene in scenes:
            offsets.append(cursor)
            if scene.srt_path and scene.duration_seconds:
                entries.append((Path(scene.srt_path), cursor))
                cursor += scene.duration_seconds
        subtitles_path = self.storage.deliverable_path(project.id, "subtitulos.srt")
        merge_srt_files(entries, subtitles_path)
        chapters_pairs = [(chapter.title, chapter.scene_index) for chapter in parsed.chapters]
        timestamps_path = self.storage.deliverable_path(project.id, "timestamps.txt")
        build_timestamps(chapters_pairs, offsets, timestamps_path)
        project.subtitles_path = str(subtitles_path)
        project.timestamps_path = str(timestamps_path)
        project.duration_seconds = round(cursor, 3)
        chapters_payload = []
        for chapter in parsed.chapters:
            index = max(0, chapter.scene_index - 1)
            seconds = offsets[index] if index < len(offsets) else 0.0
            chapters_payload.append(
                {
                    "title": chapter.title,
                    "scene_index": chapter.scene_index,
                    "seconds": round(seconds, 3),
                    "timestamp": seconds_to_youtube_timestamp(seconds),
                }
            )
        project.chapters_json = json.dumps(chapters_payload, ensure_ascii=False)
        db.add(project)
        db.commit()
        await self._log(
            project.id,
            f"Audio completado: {format_duration(cursor)} en {len(scenes)} escenas",
        )
        await self._progress(
            db,
            project,
            stage="Audio y capítulos listos",
            progress=24,
        )

    def _invalidate_animation(self, scene: Scene) -> None:
        """Elimina clips animados/postproducidos de una escena."""

        for attribute in (
            "animation_path",
            "clip_path",
            "short_animation_path",
            "short_clip_path",
        ):
            value = getattr(scene, attribute)
            if value:
                Path(value).unlink(missing_ok=True)
                setattr(scene, attribute, None)

    def _full_image_prompt(
        self, project: Project, scene: Scene, config: EffectiveConfig
    ) -> str:
        """Compone prompt + estilo base + ficha de personaje."""

        style = project.visual_style.strip() or config.visual_style
        parts = [scene.prompt.strip(), style]
        if project.persona.strip():
            parts.append(
                "character consistency reference: " + project.persona.strip()
            )
        return ", ".join(part for part in parts if part)

    def _image_key(
        self,
        project: Project,
        scene: Scene,
        config: EffectiveConfig,
        image_provider: Any,
    ) -> str:
        """Hash de caché de la ilustración procesada."""

        if scene.kind == SceneKind.QUOTE:
            payload = f"quote|{scene.quote_text}|{scene.quote_reference}"
        else:
            payload = (
                f"{self._full_image_prompt(project, scene, config)}|"
                f"{getattr(image_provider, 'name', 'image')}"
            )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    async def _stage_images(
        self,
        db: Session,
        project: Project,
        deps: PipelineDeps,
    ) -> bool:
        """Genera ilustraciones y decide si detenerse en revisión.

        Returns:
            ``True`` si el pipeline debe continuar al render.
        """

        await self._progress(
            db,
            project,
            status=ProjectStatus.GENERATING_IMAGES,
            stage="Generando ilustraciones",
            progress=26,
            log_message="Fase B: ilustraciones y limpieza de blanco",
        )
        config = load_effective_config(db, self.settings)
        scenes = self._scenes(db, project.id)
        total = max(1, len(scenes))
        failures = 0

        # Imágenes ya procesadas en disco, indexadas por prompt completo. Permite
        # reutilizar una ilustración en el Short cuando no define un PROMPT
        # distinto, sin gastar neuronas adicionales en Cloudflare.
        reusable_images: dict[str, Path] = {}
        for existing_scene in scenes:
            if existing_scene.kind != SceneKind.NORMAL:
                continue
            existing_path = existing_scene.image_16x9_path
            if not existing_path:
                continue
            existing_file = Path(existing_path)
            if existing_file.exists() and existing_file.stat().st_size > 0:
                existing_prompt = self._full_image_prompt(
                    project, existing_scene, config
                )
                reusable_images.setdefault(existing_prompt, existing_file)

        for position, scene in enumerate(scenes, start=1):
            self._check_control(db, project)
            key = self._image_key(project, scene, config, deps.image)
            image_16x9 = self.storage.scene_image_path(
                project.id, scene.index, "clean_16x9"
            )
            image_9x16 = self.storage.scene_image_path(
                project.id, scene.index, "clean_9x16"
            )
            quote_16x9 = self.storage.quote_card_path(
                project.id, scene.index, "16x9"
            )
            quote_9x16 = self.storage.quote_card_path(
                project.id, scene.index, "9x16"
            )
            if scene.kind == SceneKind.QUOTE:
                cache_ok = (
                    scene.image_hash == key
                    and quote_16x9.exists()
                    and quote_16x9.stat().st_size > 0
                    and (not scene.is_short or quote_9x16.exists())
                )
                if not cache_ok:
                    await self._log(
                        project.id,
                        f"Escena {scene.index:02d}: placa de cita",
                        scene=scene.index,
                    )
                    await asyncio.to_thread(
                        image_processor.render_quote_card,
                        scene.quote_text or "",
                        scene.quote_reference,
                        quote_16x9,
                    )
                    if scene.is_short and project.generate_short:
                        await asyncio.to_thread(
                            image_processor.render_quote_card,
                            scene.quote_text or "",
                            scene.quote_reference,
                            quote_9x16,
                            size=(1080, 1920),
                        )
                    scene.quote_image_path = str(quote_16x9)
                    if quote_9x16.exists():
                        scene.image_9x16_path = str(quote_9x16)
                    scene.image_hash = key
                    scene.status = SceneStatus.IMAGE_READY
                    scene.error_message = None
                    self._invalidate_animation(scene)
                    db.add(scene)
                    db.commit()
            else:
                wants_short = scene.is_short and project.generate_short
                has_16x9 = image_16x9.exists() and image_16x9.stat().st_size > 0
                has_9x16 = image_9x16.exists() and image_9x16.stat().st_size > 0
                stored_16x9 = (
                    Path(scene.image_16x9_path) if scene.image_16x9_path else None
                )
                stored_9x16 = (
                    Path(scene.image_9x16_path) if scene.image_9x16_path else None
                )
                disk_16x9 = (
                    image_16x9
                    if has_16x9
                    else (
                        stored_16x9
                        if stored_16x9
                        and stored_16x9.exists()
                        and stored_16x9.stat().st_size > 0
                        else None
                    )
                )
                disk_9x16 = (
                    image_9x16
                    if has_9x16
                    else (
                        stored_9x16
                        if stored_9x16
                        and stored_9x16.exists()
                        and stored_9x16.stat().st_size > 0
                        else None
                    )
                )
                # Si el archivo ya existe en disco, se reutiliza aunque el hash
                # haya cambiado (re-render o reintento): nunca se vuelve a
                # llamar a Cloudflare por una escena que ya tiene imagen válida.
                cache_ok = disk_16x9 is not None and (
                    not wants_short or disk_9x16 is not None
                )
                prompt = self._full_image_prompt(project, scene, config)
                if cache_ok and disk_16x9 is not None:
                    scene.image_16x9_path = str(disk_16x9)
                    scene.image_9x16_path = (
                        str(disk_9x16) if wants_short and disk_9x16 else None
                    )
                    scene.image_hash = key
                    scene.status = SceneStatus.IMAGE_READY
                    scene.error_message = None
                    db.add(scene)
                    db.commit()
                    reusable_images.setdefault(prompt, disk_16x9)
                    await self._log(
                        project.id,
                        f"Escena {scene.index:02d}: imagen en caché",
                        scene=scene.index,
                    )
                else:
                    reused_source = (
                        reusable_images.get(prompt)
                        if scene.is_short and wants_short
                        else None
                    )
                    try:
                        if reused_source is not None and reused_source.exists():
                            if not has_16x9:
                                image_16x9.parent.mkdir(
                                    parents=True, exist_ok=True
                                )
                                await asyncio.to_thread(
                                    shutil.copyfile,
                                    reused_source,
                                    image_16x9,
                                )

                            def _write_vertical() -> None:
                                from PIL import Image, ImageOps

                                image_9x16.parent.mkdir(
                                    parents=True, exist_ok=True
                                )
                                with Image.open(reused_source) as source_image:
                                    canvas = ImageOps.fit(
                                        source_image.convert("RGB"),
                                        (1080, 1920),
                                        method=Image.Resampling.LANCZOS,
                                    )
                                    canvas.save(image_9x16, "PNG", optimize=True)

                            if not has_9x16:
                                await asyncio.to_thread(_write_vertical)
                            scene.image_16x9_path = str(image_16x9)
                            scene.image_9x16_path = str(image_9x16)
                            scene.image_hash = key
                            scene.status = SceneStatus.IMAGE_READY
                            scene.error_message = None
                            self._invalidate_animation(scene)
                            db.add(scene)
                            db.commit()
                            reusable_images.setdefault(prompt, image_16x9)
                            await self._log(
                                project.id,
                                f"Escena {scene.index:02d}: imagen del Short "
                                "reutilizada del vídeo largo (0 neuronas)",
                                scene=scene.index,
                            )
                            progress = 26 + 18 * position / total
                            await self._progress(
                                db,
                                project,
                                stage=f"Ilustración {position}/{total}",
                                progress=progress,
                            )
                            continue

                        if requires_quota_precheck(deps.image):
                            self.usage.assert_available(db)
                            db.commit()
                        await self._log(
                            project.id,
                            f"Escena {scene.index:02d}: generando imagen",
                            scene=scene.index,
                        )
                        image_bytes = await deps.image.generate(prompt)
                        raw_path = self.storage.scene_raw_image_path(
                            project.id, scene.index
                        )
                        raw_path.parent.mkdir(parents=True, exist_ok=True)
                        raw_path.write_bytes(image_bytes)
                        await asyncio.to_thread(
                            image_processor.process_scene_image,
                            image_bytes,
                            image_16x9,
                            image_9x16 if wants_short else None,
                        )
                        scene.raw_image_path = str(raw_path)
                        scene.image_16x9_path = str(image_16x9)
                        scene.image_9x16_path = (
                            str(image_9x16) if wants_short else None
                        )
                        scene.image_hash = key
                        scene.status = SceneStatus.IMAGE_READY
                        scene.error_message = None
                        self._invalidate_animation(scene)
                        db.add(scene)
                        db.commit()
                        reusable_images.setdefault(prompt, image_16x9)
                        await self._log(
                            project.id,
                            f"Escena {scene.index:02d}: imagen lista",
                            scene=scene.index,
                        )
                    except ProviderQuotaError:
                        db.rollback()
                        raise
                    except (ImageProviderError, ProviderError) as exc:
                        failures += 1
                        scene.error_message = str(exc)
                        scene.status = SceneStatus.ERROR
                        db.add(scene)
                        db.commit()
                        await self._log(
                            project.id,
                            f"Escena {scene.index:02d} falló: {exc}",
                            level="error",
                            scene=scene.index,
                        )
            progress = 26 + 18 * position / total
            await self._progress(
                db,
                project,
                stage=f"Ilustración {position}/{total}",
                progress=progress,
            )

        await self._rebuild_contact_sheet(db, project)
        if failures:
            await self._progress(
                db,
                project,
                status=ProjectStatus.AWAITING_REVIEW,
                stage="Revisión visual: hay escenas fallidas",
                progress=45,
                log_message=f"{failures} escena(s) fallaron. Regénelas y apruebe.",
            )
            return False
        if project.pause_for_review and not project.review_approved:
            await self._progress(
                db,
                project,
                status=ProjectStatus.AWAITING_REVIEW,
                stage="Esperando revisión visual",
                progress=45,
                log_message="Fase B completada. Revise la hoja de contacto y apruebe.",
            )
            return False
        await self._progress(
            db,
            project,
            stage="Ilustraciones aprobadas",
            progress=46,
        )
        return True

    async def _rebuild_contact_sheet(self, db: Session, project: Project) -> Path:
        """Reconstruye la hoja de contacto con todas las escenas."""

        scenes = self._scenes(db, project.id)
        entries: list[tuple[int, Path]] = []
        for scene in scenes:
            image_path = scene.quote_image_path or scene.image_16x9_path
            entries.append(
                (
                    scene.index,
                    Path(image_path) if image_path else Path("/nonexistent"),
                )
            )
        output = self.storage.deliverable_path(project.id, "contact_sheet.jpg")
        await asyncio.to_thread(image_processor.make_contact_sheet, entries, output)
        project.contact_sheet_path = str(output)
        db.add(project)
        db.commit()
        return output

    def _asset_path(self, db: Session, asset_id: str | None) -> Path | None:
        """Resuelve la ruta de un activo si existe."""

        if not asset_id:
            return None
        asset = db.get(Asset, asset_id)
        if asset is None:
            return None
        path = Path(asset.path)
        return path if path.exists() else None

    async def _stage_render(
        self,
        db: Session,
        project: Project,
        deps: PipelineDeps,
        parsed: ParsedScript,
    ) -> None:
        """Anima, postproduce, concatena y genera entregables."""

        await self._progress(
            db,
            project,
            status=ProjectStatus.RENDERING,
            stage="Animando escenas",
            progress=47,
            log_message="Fase C/D: animación y postproducción",
        )
        parchment = self._asset_path(db, project.parchment_asset_id)
        if parchment is None:
            parchment = await self.ensure_default_parchment()
        seal = self._asset_path(db, project.seal_asset_id)
        music = self._asset_path(db, project.music_asset_id)
        scenes = self._scenes(db, project.id)
        total = max(1, len(scenes))
        clips: list[Path] = []
        for position, scene in enumerate(scenes, start=1):
            self._check_control(db, project)
            if not scene.audio_path or not scene.srt_path or not scene.duration_seconds:
                raise PipelineError(
                    f"La escena {scene.index} no tiene audio listo"
                )
            if scene.kind == SceneKind.QUOTE:
                source_image = scene.quote_image_path
            else:
                source_image = scene.image_16x9_path
            if not source_image or not Path(source_image).exists():
                raise PipelineError(
                    f"La escena {scene.index} no tiene imagen lista"
                )
            animation = Path(
                scene.animation_path
                or self.storage.scene_animation_path(project.id, scene.index, False)
            )
            clip = Path(
                scene.clip_path
                or self.storage.scene_clip_path(project.id, scene.index, False)
            )
            if not animation.exists() or animation.stat().st_size == 0:
                await self._log(
                    project.id,
                    f"Escena {scene.index:02d}: animando trazo",
                    scene=scene.index,
                )
                if scene.kind == SceneKind.QUOTE:
                    await deps.animator.render_static_card(
                        Path(source_image),
                        scene.duration_seconds,
                        animation,
                        width=1920,
                        height=1080,
                    )
                else:
                    await deps.animator.render(
                        Path(source_image),
                        scene.duration_seconds,
                        animation,
                        width=1920,
                        height=1080,
                        scene_index=scene.index,
                    )
                scene.animation_path = str(animation)
                db.add(scene)
                db.commit()
            if not clip.exists() or clip.stat().st_size == 0:
                await deps.ffmpeg.build_clip(
                    animation,
                    Path(scene.audio_path),
                    clip,
                    scene.duration_seconds,
                    parchment,
                    seal_path=seal,
                    width=1920,
                    height=1080,
                    use_parchment=self.settings.use_parchment,
                )
                scene.clip_path = str(clip)
                scene.status = SceneStatus.RENDERED
                db.add(scene)
                db.commit()
            clips.append(clip)
            progress = 47 + 23 * position / total
            await self._progress(
                db,
                project,
                stage=f"Animación y postproducción {position}/{total}",
                progress=progress,
            )

        concat_path = self.storage.ensure_project_layout(project.id)["tmp"] / "video_concat.mp4"
        await self._log(project.id, "Concatenando clips con -c copy")
        await deps.ffmpeg.concat(clips, concat_path)
        final_video = self.storage.deliverable_path(project.id, "video_final.mp4")
        await self._log(project.id, "Mezclando música de fondo")
        await deps.ffmpeg.mix_music(concat_path, music, final_video)
        project.final_video_path = str(final_video)
        project.duration_seconds = await deps.ffmpeg.probe_duration(final_video)
        db.add(project)
        db.commit()
        await self._progress(
            db,
            project,
            stage="Vídeo 16:9 listo",
            progress=78,
            log_message=f"Vídeo principal completado: {format_duration(project.duration_seconds)}",
        )

        if project.generate_short:
            short_scenes = [scene for scene in scenes if scene.is_short]
            if short_scenes:
                await self._stage_short(
                    db,
                    project,
                    deps,
                    parchment,
                    seal,
                    music,
                    short_scenes,
                )
            else:
                await self._log(
                    project.id,
                    "No hay escenas [SHORT]: se omite el vídeo vertical",
                    level="warning",
                )

        project.status = ProjectStatus.COMPLETED
        project.current_stage = "Completado"
        project.progress = 100.0
        project.review_approved = True
        project.completed_at = utcnow()
        project.error_message = None
        db.add(project)
        db.commit()
        await self._log(
            project.id,
            f"Proyecto completado: {format_duration(project.duration_seconds)}",
        )
        await self._publish_project(project)

    async def _stage_short(
        self,
        db: Session,
        project: Project,
        deps: PipelineDeps,
        parchment: Path,
        seal: Path | None,
        music: Path | None,
        short_scenes: list[Scene],
    ) -> None:
        """Genera el Short 9:16 con subtítulos quemados."""

        await self._progress(
            db,
            project,
            stage="Generando Short 9:16",
            progress=80,
            log_message="Fase E: Short vertical con subtítulos quemados",
        )
        short_clips: list[Path] = []
        total = max(1, len(short_scenes))
        for position, scene in enumerate(short_scenes, start=1):
            self._check_control(db, project)
            if scene.kind == SceneKind.QUOTE:
                source = scene.image_9x16_path or scene.quote_image_path
                if not source or not Path(source).exists():
                    quote_9x16 = self.storage.quote_card_path(
                        project.id, scene.index, "9x16"
                    )
                    await asyncio.to_thread(
                        image_processor.render_quote_card,
                        scene.quote_text or "",
                        scene.quote_reference,
                        quote_9x16,
                        size=(1080, 1920),
                    )
                    scene.image_9x16_path = str(quote_9x16)
                    source = str(quote_9x16)
            else:
                source = scene.image_9x16_path
                if not source or not Path(source).exists():
                    target = self.storage.scene_image_path(
                        project.id, scene.index, "clean_9x16"
                    )
                    if scene.image_16x9_path and Path(scene.image_16x9_path).exists():
                        from PIL import Image, ImageOps

                        source_16x9 = str(scene.image_16x9_path)

                        def _write_vertical() -> None:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with Image.open(source_16x9) as source_image:
                                canvas = ImageOps.fit(
                                    source_image.convert("RGB"),
                                    (1080, 1920),
                                    method=Image.Resampling.LANCZOS,
                                )
                                canvas.save(target, "PNG", optimize=True)

                        await asyncio.to_thread(_write_vertical)
                        scene.image_9x16_path = str(target)
                        source = str(target)
                if not source or not Path(source).exists():
                    raise PipelineError(
                        f"El Short no tiene imagen 9:16 en la escena {scene.index}"
                    )
            if not scene.duration_seconds or not scene.audio_path or not scene.srt_path:
                raise PipelineError(
                    f"El Short no tiene audio en la escena {scene.index}"
                )
            animation = Path(
                scene.short_animation_path
                or self.storage.scene_animation_path(project.id, scene.index, True)
            )
            clip = Path(
                scene.short_clip_path
                or self.storage.scene_clip_path(project.id, scene.index, True)
            )
            if not animation.exists() or animation.stat().st_size == 0:
                if scene.kind == SceneKind.QUOTE:
                    await deps.animator.render_static_card(
                        Path(source),
                        scene.duration_seconds,
                        animation,
                        width=1080,
                        height=1920,
                    )
                else:
                    await deps.animator.render(
                        Path(source),
                        scene.duration_seconds,
                        animation,
                        width=1080,
                        height=1920,
                        scene_index=scene.index,
                    )
                scene.short_animation_path = str(animation)
                db.add(scene)
                db.commit()
            if not clip.exists() or clip.stat().st_size == 0:
                await deps.ffmpeg.build_clip(
                    animation,
                    Path(scene.audio_path),
                    clip,
                    scene.duration_seconds,
                    parchment,
                    seal_path=seal,
                    width=1080,
                    height=1920,
                    subtitles_path=Path(scene.srt_path),
                    burn_subtitles=True,
                    use_parchment=self.settings.use_parchment,
                )
                scene.short_clip_path = str(clip)
                db.add(scene)
                db.commit()
            short_clips.append(clip)
            await self._progress(
                db,
                project,
                stage=f"Short {position}/{total}",
                progress=80 + 8 * position / total,
            )

        config = load_effective_config(db, self.settings)
        closing_image = self.storage.ensure_project_layout(project.id)["short"] / "closing_card.png"
        await asyncio.to_thread(
            image_processor.render_closing_card,
            config.short_closing_text,
            closing_image,
        )
        closing_animation = (
            self.storage.ensure_project_layout(project.id)["short"] / "closing_anim.mp4"
        )
        await deps.animator.render_static_card(
            closing_image,
            self.settings.short_closing_duration,
            closing_animation,
            width=1080,
            height=1920,
        )
        closing_audio = (
            self.storage.ensure_project_layout(project.id)["short"] / "closing_silence.mp3"
        )
        await create_silence_audio(
            closing_audio,
            self.settings.short_closing_duration,
            self.settings.ffmpeg_bin,
        )
        closing_clip = (
            self.storage.ensure_project_layout(project.id)["short"] / "closing_clip.mp4"
        )
        await deps.ffmpeg.build_clip(
            closing_animation,
            closing_audio,
            closing_clip,
            self.settings.short_closing_duration,
            parchment,
            seal_path=seal,
            width=1080,
            height=1920,
            use_parchment=self.settings.use_parchment,
        )
        short_clips.append(closing_clip)
        short_concat = (
            self.storage.ensure_project_layout(project.id)["tmp"] / "short_concat.mp4"
        )
        await deps.ffmpeg.concat(short_clips, short_concat)
        short_final = self.storage.deliverable_path(project.id, "short_01.mp4")
        await deps.ffmpeg.mix_music(short_concat, music, short_final)
        project.short_video_path = str(short_final)
        db.add(project)
        db.commit()
        await self._progress(
            db,
            project,
            stage="Short 9:16 listo",
            progress=90,
            log_message="Short vertical completado",
        )

    async def update_scene(
        self,
        scene_id: int,
        *,
        prompt: str | None = None,
        text: str | None = None,
    ) -> Scene:
        """Edita prompt/texto e invalida la caché necesaria.

        Args:
            scene_id: Identificador de la escena.
            prompt: Nuevo prompt visual.
            text: Nueva narración.

        Returns:
            Escena actualizada.

        Raises:
            PipelineBusyError: Si hay un render activo.
            PipelineError: Si la escena no existe.
        """

        if self._lock.locked():
            raise PipelineBusyError("No se puede editar durante un render")
        db = self.session_factory()
        try:
            scene = db.get(Scene, scene_id)
            if scene is None:
                raise PipelineError(f"Escena no encontrada: {scene_id}")
            project = self._load_project(db, scene.project_id)
            if prompt is not None:
                scene.prompt = prompt.strip()
                scene.image_hash = ""
                for attribute in (
                    "raw_image_path",
                    "image_16x9_path",
                    "image_9x16_path",
                ):
                    value = getattr(scene, attribute)
                    if value:
                        Path(value).unlink(missing_ok=True)
                    setattr(scene, attribute, None)
                self._invalidate_animation(scene)
            if text is not None:
                scene.text = text.strip()
                scene.audio_hash = ""
                scene.duration_seconds = None
                for attribute in ("audio_path", "srt_path"):
                    value = getattr(scene, attribute)
                    if value:
                        Path(value).unlink(missing_ok=True)
                    setattr(scene, attribute, None)
                self._invalidate_animation(scene)
            project.review_approved = False
            if project.status == ProjectStatus.COMPLETED:
                self._remove_final_outputs(project)
                project.status = ProjectStatus.AWAITING_REVIEW
                project.progress = min(project.progress, 45.0)
                project.current_stage = "Revisión visual"
            db.add(scene)
            db.add(project)
            db.commit()
            await self._log(
                project.id,
                f"Escena {scene.index:02d} editada; se regenerará al continuar",
            )
            await self._publish_project(project)
            return scene
        finally:
            db.close()

    async def regenerate_scene(
        self, scene_id: int, prompt: str | None = None
    ) -> Scene:
        """Regenera una sola imagen invalidando únicamente su caché.

        Args:
            scene_id: Identificador de la escena.
            prompt: Nuevo prompt opcional.

        Returns:
            Escena actualizada.

        Raises:
            PipelineBusyError: Si hay un render activo.
            PipelineError: Si la escena no existe o falla la generación.
        """

        if self._lock.locked():
            raise PipelineBusyError("El worker está procesando otro proyecto")
        async with self._lock:
            db = self.session_factory()
            deps: PipelineDeps | None = None
            try:
                scene = db.get(Scene, scene_id)
                if scene is None:
                    raise PipelineError(f"Escena no encontrada: {scene_id}")
                project = self._load_project(db, scene.project_id)
                if prompt is not None:
                    scene.prompt = prompt.strip()
                scene.error_message = None
                db.add(scene)
                db.commit()
                config = load_effective_config(db, self.settings)
                deps = self._get_deps(db)
                if scene.kind == SceneKind.QUOTE:
                    quote_16x9 = self.storage.quote_card_path(
                        project.id, scene.index, "16x9"
                    )
                    await asyncio.to_thread(
                        image_processor.render_quote_card,
                        scene.quote_text or "",
                        scene.quote_reference,
                        quote_16x9,
                    )
                    scene.quote_image_path = str(quote_16x9)
                    if scene.is_short and project.generate_short:
                        quote_9x16 = self.storage.quote_card_path(
                            project.id, scene.index, "9x16"
                        )
                        await asyncio.to_thread(
                            image_processor.render_quote_card,
                            scene.quote_text or "",
                            scene.quote_reference,
                            quote_9x16,
                            size=(1080, 1920),
                        )
                        scene.image_9x16_path = str(quote_9x16)
                    scene.image_hash = self._image_key(
                        project, scene, config, deps.image
                    )
                else:
                    prompt_full = self._full_image_prompt(project, scene, config)
                    if requires_quota_precheck(deps.image):
                        self.usage.assert_available(db)
                        db.commit()
                    image_bytes = await deps.image.generate(prompt_full)
                    raw_path = self.storage.scene_raw_image_path(
                        project.id, scene.index
                    )
                    raw_path.parent.mkdir(parents=True, exist_ok=True)
                    raw_path.write_bytes(image_bytes)
                    image_16x9 = self.storage.scene_image_path(
                        project.id, scene.index, "clean_16x9"
                    )
                    image_9x16 = (
                        self.storage.scene_image_path(
                            project.id, scene.index, "clean_9x16"
                        )
                        if scene.is_short and project.generate_short
                        else None
                    )
                    await asyncio.to_thread(
                        image_processor.process_scene_image,
                        image_bytes,
                        image_16x9,
                        image_9x16,
                    )
                    scene.raw_image_path = str(raw_path)
                    scene.image_16x9_path = str(image_16x9)
                    scene.image_9x16_path = (
                        str(image_9x16) if image_9x16 else None
                    )
                    scene.image_hash = self._image_key(
                        project, scene, config, deps.image
                    )
                scene.status = SceneStatus.IMAGE_READY
                self._invalidate_animation(scene)
                db.add(scene)
                db.commit()
                await self._rebuild_contact_sheet(db, project)
                self._remove_final_outputs(project)
                project.status = ProjectStatus.AWAITING_REVIEW
                project.review_approved = False
                project.progress = min(project.progress or 45.0, 45.0)
                project.current_stage = "Revisión visual"
                db.add(project)
                db.commit()
                await self._log(
                    project.id,
                    f"Escena {scene.index:02d} regenerada; apruebe para re-renderizar",
                )
                await self._publish_project(project)
                return scene
            except ProviderQuotaError as exc:
                db.rollback()
                scene.error_message = str(exc)
                scene.status = SceneStatus.ERROR
                db.add(scene)
                db.commit()
                await self._log(
                    project.id,
                    f"Escena {scene.index:02d} falló: {exc}",
                    level="error",
                    scene=scene.index,
                )
                await self._publish_project(project)
                raise ProviderQuotaError(str(exc)) from exc
            except (ImageProviderError, ProviderError) as exc:
                db.rollback()
                scene.error_message = str(exc)
                scene.status = SceneStatus.ERROR
                db.add(scene)
                db.commit()
                await self._log(
                    project.id,
                    f"Escena {scene.index:02d} falló: {exc}",
                    level="error",
                    scene=scene.index,
                )
                await self._publish_project(project)
                raise PipelineError(str(exc)) from exc
            except Exception:
                db.rollback()
                raise
            finally:
                if deps is not None:
                    try:
                        await deps.aclose()
                    except Exception:  # pragma: no cover
                        logger.exception("Error cerrando proveedores")
                db.close()

    def _remove_final_outputs(self, project: Project) -> None:
        """Elimina entregables obsoletos tras cambiar una escena."""

        for attribute in ("final_video_path", "short_video_path"):
            value = getattr(project, attribute)
            if value:
                Path(value).unlink(missing_ok=True)
                setattr(project, attribute, None)

    async def cleanup_temporary(self, project_id: str) -> list[str]:
        """Elimina intermedios pesados conservando entregables."""

        if self._lock.locked():
            raise PipelineBusyError("No se puede limpiar durante un render")
        removed = await asyncio.to_thread(
            self.storage.cleanup_temporary, project_id
        )
        db = self.session_factory()
        try:
            project = self._load_project(db, project_id)
            for scene in self._scenes(db, project_id):
                scene.animation_path = None
                scene.clip_path = None
                scene.short_animation_path = None
                scene.short_clip_path = None
                db.add(scene)
            db.commit()
            await self._log(project.id, "Archivos temporales eliminados")
        finally:
            db.close()
        return removed
