"""Esquemas Pydantic v2 de entrada y salida de la API."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .models import AssetKind, ProjectStatus, SceneKind, SceneStatus


def format_duration(seconds: float | None) -> str:
    """Formatea una duración como ``MM:SS`` o ``H:MM:SS``.

    Args:
        seconds: Segundos a formatear.

    Returns:
        Cadena legible para el dashboard.
    """

    total = max(0, int(round(seconds or 0)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


class ChapterOut(BaseModel):
    """Capítulo oficial para la descripción de YouTube."""

    title: str
    scene_index: int = 0
    seconds: float = 0.0
    timestamp: str = "00:00"


class ValidationOut(BaseModel):
    """Resultado del parser de guion para el editor en tiempo real."""

    words: int = 0
    characters: int = 0
    scenes: int = 0
    normal_scenes: int = 0
    quote_scenes: int = 0
    short_scenes: int = 0
    estimated_duration_seconds: float = 0.0
    estimated_duration_label: str = "00:00"
    estimated_neurons: int = 0
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    chapters: list[ChapterOut] = Field(default_factory=list)
    short_estimated_seconds: float = 0.0


class ProjectCreate(BaseModel):
    """Payload para crear un proyecto."""

    title: str = Field(min_length=1, max_length=240)
    script_text: str = ""
    voice: str | None = None
    voice_rate: str | None = None
    visual_style: str | None = None
    persona: str = ""
    pause_for_review: bool = True
    generate_short: bool = True
    music_asset_id: str | None = None
    parchment_asset_id: str | None = None
    seal_asset_id: str | None = None


class ProjectUpdate(BaseModel):
    """Payload de actualización parcial de un proyecto."""

    title: str | None = Field(default=None, min_length=1, max_length=240)
    script_text: str | None = None
    voice: str | None = None
    voice_rate: str | None = None
    visual_style: str | None = None
    persona: str | None = None
    pause_for_review: bool | None = None
    generate_short: bool | None = None
    music_asset_id: str | None = None
    parchment_asset_id: str | None = None
    seal_asset_id: str | None = None


class ValidateRequest(BaseModel):
    """Payload para validar un guion sin guardarlo."""

    script_text: str


class BatchQueueRequest(BaseModel):
    """Payload para encolar varios proyectos de golpe."""

    project_ids: list[str] = Field(min_length=1)


class StartRequest(BaseModel):
    """Opciones al lanzar un proyecto."""

    force: bool = False


class SceneUpdate(BaseModel):
    """Edición manual de una escena."""

    prompt: str | None = None
    text: str | None = None


class SceneRegenerateRequest(BaseModel):
    """Regeneración de la imagen de una escena."""

    prompt: str | None = None


class SceneOut(BaseModel):
    """Escena expuesta al frontend sin rutas internas del sistema."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: str
    index: int
    kind: SceneKind
    status: SceneStatus
    text: str
    prompt: str
    chapter_title: str | None = None
    quote_text: str | None = None
    quote_reference: str | None = None
    is_short: bool
    duration_seconds: float | None = None
    duration_label: str = "00:00"
    has_audio: bool = False
    has_image: bool = False
    image_url: str | None = None
    audio_url: str | None = None
    error_message: str | None = None
    updated_at: datetime | None = None

    @classmethod
    def from_scene(cls, scene: Any) -> "SceneOut":
        """Construye el esquema a partir de un modelo ``Scene``.

        Args:
            scene: Instancia ORM de escena.

        Returns:
            Esquema listo para serializar.
        """

        image_path = (
            scene.quote_image_path
            if scene.kind == SceneKind.QUOTE
            else scene.image_16x9_path
        )
        has_image = bool(image_path and Path(image_path).exists())
        has_audio = bool(scene.audio_path and Path(scene.audio_path).exists())
        version = int(scene.updated_at.timestamp()) if scene.updated_at else 0
        return cls(
            id=scene.id,
            project_id=scene.project_id,
            index=scene.index,
            kind=scene.kind,
            status=scene.status,
            text=scene.text,
            prompt=scene.prompt,
            chapter_title=scene.chapter_title,
            quote_text=scene.quote_text,
            quote_reference=scene.quote_reference,
            is_short=scene.is_short,
            duration_seconds=scene.duration_seconds,
            duration_label=format_duration(scene.duration_seconds),
            has_audio=has_audio,
            has_image=has_image,
            image_url=(
                f"/api/scenes/{scene.id}/image?v={version}" if has_image else None
            ),
            audio_url=(
                f"/api/scenes/{scene.id}/audio?v={version}" if has_audio else None
            ),
            error_message=scene.error_message,
            updated_at=scene.updated_at,
        )


class DeliverableOut(BaseModel):
    """Archivo final descargable."""

    key: str
    label: str
    url: str
    filename: str
    available: bool
    size_bytes: int = 0


class ProjectSummary(BaseModel):
    """Vista compacta usada en el dashboard y la cola."""

    id: str
    title: str
    status: ProjectStatus
    progress: float
    current_stage: str
    duration_seconds: float | None
    estimated_duration_seconds: float
    duration_label: str
    scene_count: int
    short_scene_count: int
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    queue_position: float | None
    has_video: bool
    has_short: bool
    is_paused: bool

    @classmethod
    def from_project(cls, project: Any) -> "ProjectSummary":
        """Construye un resumen de proyecto.

        Args:
            project: Instancia ORM de proyecto con escenas cargadas.

        Returns:
            Esquema compacto.
        """

        scenes = list(getattr(project, "scenes", []) or [])
        return cls(
            id=project.id,
            title=project.title,
            status=project.status,
            progress=project.progress,
            current_stage=project.current_stage,
            duration_seconds=project.duration_seconds,
            estimated_duration_seconds=project.estimated_duration_seconds,
            duration_label=format_duration(
                project.duration_seconds or project.estimated_duration_seconds
            ),
            scene_count=len(scenes),
            short_scene_count=sum(1 for scene in scenes if scene.is_short),
            error_message=project.error_message,
            created_at=project.created_at,
            updated_at=project.updated_at,
            queue_position=project.queue_position,
            has_video=bool(
                project.final_video_path and Path(project.final_video_path).exists()
            ),
            has_short=bool(
                project.short_video_path and Path(project.short_video_path).exists()
            ),
            is_paused=project.is_paused,
        )


class ProjectOut(ProjectSummary):
    """Detalle editable de un proyecto."""

    script_text: str
    voice: str
    voice_rate: str
    visual_style: str
    persona: str
    pause_for_review: bool
    review_approved: bool
    generate_short: bool
    music_asset_id: str | None
    parchment_asset_id: str | None
    seal_asset_id: str | None
    chapters: list[ChapterOut] = Field(default_factory=list)
    has_subtitles: bool
    has_timestamps: bool
    has_contact_sheet: bool

    @classmethod
    def from_project(cls, project: Any) -> "ProjectOut":
        """Construye el detalle de un proyecto.

        Args:
            project: Instancia ORM.

        Returns:
            Esquema completo sin secretos ni rutas absolutas.
        """

        summary = ProjectSummary.from_project(project).model_dump()
        chapters: list[ChapterOut] = []
        try:
            raw = json.loads(project.chapters_json or "[]")
            chapters = [ChapterOut.model_validate(item) for item in raw]
        except (ValueError, TypeError):
            chapters = []
        return cls(
            **summary,
            script_text=project.script_text,
            voice=project.voice,
            voice_rate=project.voice_rate,
            visual_style=project.visual_style,
            persona=project.persona,
            pause_for_review=project.pause_for_review,
            review_approved=project.review_approved,
            generate_short=project.generate_short,
            music_asset_id=project.music_asset_id,
            parchment_asset_id=project.parchment_asset_id,
            seal_asset_id=project.seal_asset_id,
            chapters=chapters,
            has_subtitles=bool(
                project.subtitles_path and Path(project.subtitles_path).exists()
            ),
            has_timestamps=bool(
                project.timestamps_path and Path(project.timestamps_path).exists()
            ),
            has_contact_sheet=bool(
                project.contact_sheet_path
                and Path(project.contact_sheet_path).exists()
            ),
        )


class ProjectDetail(ProjectOut):
    """Proyecto con escenas y entregables disponibles."""

    scenes: list[SceneOut] = Field(default_factory=list)
    deliverables: list[DeliverableOut] = Field(default_factory=list)

    @classmethod
    def from_project(cls, project: Any) -> "ProjectDetail":
        """Construye el detalle con escenas.

        Args:
            project: Instancia ORM con relaciones cargadas.

        Returns:
            Esquema de detalle.
        """

        base = ProjectOut.from_project(project)
        scenes = [SceneOut.from_scene(scene) for scene in project.scenes]
        return cls(
            **base.model_dump(),
            scenes=scenes,
            deliverables=build_deliverables(project),
        )


def build_deliverables(project: Any) -> list[DeliverableOut]:
    """Genera la lista de entregables existentes de un proyecto.

    Args:
        project: Instancia ORM.

    Returns:
        Lista de archivos finales con URL de descarga.
    """

    project_id = project.id
    definitions: list[tuple[str, str, str | None, str]] = [
        (
            "video_final",
            "Vídeo final 16:9",
            project.final_video_path,
            "video_final.mp4",
        ),
        ("short", "Short 9:16", project.short_video_path, "short_01.mp4"),
        ("subtitles", "Subtítulos SRT", project.subtitles_path, "subtitulos.srt"),
        ("timestamps", "Capítulos YouTube", project.timestamps_path, "timestamps.txt"),
        (
            "contact_sheet",
            "Hoja de contacto",
            project.contact_sheet_path,
            "contact_sheet.jpg",
        ),
    ]
    result: list[DeliverableOut] = []
    for key, label, path, filename in definitions:
        exists = bool(path and Path(path).exists())
        size = Path(path).stat().st_size if exists and path else 0
        result.append(
            DeliverableOut(
                key=key,
                label=label,
                url=f"/api/projects/{project_id}/file/{key}",
                filename=filename,
                available=exists,
                size_bytes=size,
            )
        )
    return result


class AssetOut(BaseModel):
    """Activo persistente del estudio."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: AssetKind
    name: str
    original_filename: str
    mime_type: str
    size_bytes: int
    created_at: datetime
    url: str = ""

    @classmethod
    def from_asset(cls, asset: Any) -> "AssetOut":
        """Construye el activo con su URL de descarga."""

        return cls(
            id=asset.id,
            kind=asset.kind,
            name=asset.name,
            original_filename=asset.original_filename,
            mime_type=asset.mime_type,
            size_bytes=asset.size_bytes,
            created_at=asset.created_at,
            url=f"/api/assets/{asset.id}/file",
        )


class SettingsOut(BaseModel):
    """Configuración segura expuesta al frontend (sin secretos)."""

    cf_account_id: str
    cf_api_token_masked: str | None
    cf_api_token_configured: bool
    image_provider: str
    pollinations_token_masked: str | None
    pollinations_token_configured: bool
    default_voice: str
    default_rate: str
    visual_style: str
    music_volume: float
    short_closing_text: str
    piper_bin: str
    piper_model: str
    piper_available: bool


class SettingsUpdate(BaseModel):
    """Actualización de configuración. Los secretos vacíos no se cambian."""

    cf_account_id: str | None = None
    cf_api_token: str | None = None
    clear_cf_api_token: bool = False
    image_provider: str | None = None
    pollinations_token: str | None = None
    clear_pollinations_token: bool = False
    default_voice: str | None = None
    default_rate: str | None = None
    visual_style: str | None = None
    music_volume: float | None = Field(default=None, ge=0, le=1)
    short_closing_text: str | None = None
    piper_bin: str | None = None
    piper_model: str | None = None


class UsageOut(BaseModel):
    """Consumo diario de Cloudflare Workers AI."""

    usage_date: date
    images_generated: int
    neurons_used: int
    neuron_limit: int
    neurons_remaining: int
    images_remaining: int
    percent_used: float
    resets_at_utc: datetime
    neurons_per_image: int


class VoiceOption(BaseModel):
    """Voz disponible en edge-tts."""

    short_name: str
    display_name: str
    gender: str
    locale: str


class QueueItemOut(BaseModel):
    """Elemento de la cola FIFO."""

    project_id: str
    title: str
    status: ProjectStatus
    queue_position: float | None


class QueueStatusOut(BaseModel):
    """Estado del worker y de la cola."""

    worker_enabled: bool
    worker_state: str
    active: bool
    current_project_id: str | None = None
    current_project_title: str | None = None
    current_scene: int | None = None
    total_scenes: int | None = None
    queued: list[QueueItemOut] = Field(default_factory=list)


class MessageOut(BaseModel):
    """Respuesta simple de operaciones."""

    ok: bool = True
    message: str


class TestConnectionOut(BaseModel):
    """Resultado de una prueba de conexión."""

    ok: bool
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class HealthOut(BaseModel):
    """Estado del healthcheck."""

    status: str
    version: str
    components: dict[str, Any]
    timestamp: datetime


class LogEntryOut(BaseModel):
    """Línea de log persistente."""

    timestamp: datetime
    level: str
    message: str
