"""Pruebas de la máquina de estados del orquestador."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageOps
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import Project, ProjectStatus, Scene, SceneStatus
from app.pipeline.deps import PipelineDeps
from app.pipeline.ffmpeg_engine import FFmpegEngine
from app.pipeline.orchestrator import Orchestrator
from app.pipeline.subtitles import text_to_srt
from app.providers.base import ImageProvider, TTSProvider
from app.services.events import EventBus
from app.services.storage import Storage
from app.services.usage_tracker import UsageTracker
from app.utils.media import create_silence_audio, probe_media


class FakeTTS(TTSProvider):
    """TTS determinista que produce un segundo de silencio."""

    name = "fake-tts"

    def __init__(self) -> None:
        self.calls = 0

    async def synthesize(
        self,
        text: str,
        voice: str,
        rate: str,
        mp3_path: Path,
        srt_path: Path,
    ) -> None:
        self.calls += 1
        await create_silence_audio(mp3_path, 1.0)
        text_to_srt(text, 1.0, srt_path)

    async def test_connection(self) -> dict[str, Any]:
        return {"ok": True}


class FakeImage(ImageProvider):
    """Generador de imágenes PNG determinista."""

    name = "fake-image"
    neuron_cost = 0

    def __init__(self) -> None:
        self.calls = 0
        self.prompts: list[str] = []

    async def generate(self, prompt: str) -> bytes:
        self.calls += 1
        self.prompts.append(prompt)
        image = Image.new("RGB", (512, 512), "white")
        from PIL import ImageDraw

        draw = ImageDraw.Draw(image)
        draw.ellipse((100, 100, 400, 400), outline="black", width=12)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    async def test_connection(self) -> dict[str, Any]:
        return {"ok": True}


class FakeAnimator:
    """Sustituye whiteboard-animator por una placa estática animada."""

    def __init__(self) -> None:
        from app.pipeline.animator import DrawingHandAnimator

        self._helper = DrawingHandAnimator(ffmpeg_bin="ffmpeg", timeout=120)
        self.calls = 0

    async def render(
        self,
        image_path: Path,
        duration: float,
        output_path: Path,
        *,
        width: int = 1920,
        height: int = 1080,
        scene_index: int = 0,
    ) -> Path:
        del scene_index
        self.calls += 1
        return await self._helper.render_static_card(
            image_path, duration, output_path, width=width, height=height, fade_in=0.2
        )

    async def render_static_card(
        self,
        image_path: Path,
        duration: float,
        output_path: Path,
        *,
        width: int = 1920,
        height: int = 1080,
        fade_in: float = 0.6,
    ) -> Path:
        self.calls += 1
        return await self._helper.render_static_card(
            image_path,
            duration,
            output_path,
            width=width,
            height=height,
            fade_in=fade_in,
        )


@pytest.fixture
def orchestrator(tmp_path: Path) -> tuple[Orchestrator, FakeTTS, FakeImage, FakeAnimator]:
    settings = get_settings()
    storage = Storage(settings)
    events = EventBus(storage.log_path)
    usage = UsageTracker(settings)
    tts = FakeTTS()
    image = FakeImage()
    animator = FakeAnimator()
    deps = PipelineDeps(
        tts=tts,
        image=image,
        animator=animator,  # type: ignore[arg-type]
        ffmpeg=FFmpegEngine(),
    )
    instance = Orchestrator(
        SessionLocal,
        settings,
        events,
        storage,
        usage,
        deps=deps,
    )
    return instance, tts, image, animator


def _create_project(
    db,
    *,
    pause: bool = True,
    generate_short: bool = False,
    script: str | None = None,
) -> Project:
    project = Project(
        title="Proyecto de prueba",
        script_text=script
        or (
            "PROMPT: A shepherd with a staff, black ink\n"
            "TEXTO: En el principio Dios creó los cielos y la tierra.\n\n"
            "[CAPITULO: La promesa]\n"
            "PROMPT: A shining star over Bethlehem\n"
            "TEXTO: Una estrella guió a los sabios hacia el niño."
        ),
        voice="es-CO-GonzaloNeural",
        voice_rate="-4%",
        pause_for_review=pause,
        generate_short=generate_short,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@pytest.mark.asyncio
async def test_full_state_machine_review_regenerate_and_resume(
    orchestrator: tuple[Orchestrator, FakeTTS, FakeImage, FakeAnimator],
) -> None:
    instance, tts, image, animator = orchestrator
    db = SessionLocal()
    project = _create_project(db)
    project_id = project.id
    db.close()

    await instance.process(project_id)
    db = SessionLocal()
    project = db.get(Project, project_id)
    assert project is not None
    assert project.status == ProjectStatus.AWAITING_REVIEW
    scenes = list(
        db.scalars(select(Scene).where(Scene.project_id == project_id).order_by(Scene.index))
    )
    assert len(scenes) == 2
    assert image.calls == 2
    assert tts.calls == 2
    assert all(scene.image_16x9_path and Path(scene.image_16x9_path).exists() for scene in scenes)
    assert project.contact_sheet_path and Path(project.contact_sheet_path).exists()
    old_hashes = {scene.id: scene.image_hash for scene in scenes}
    first_scene_id = scenes[0].id

    await instance.regenerate_scene(first_scene_id, "A new prompt with a dove")
    db.close()
    db = SessionLocal()
    scenes = list(
        db.scalars(select(Scene).where(Scene.project_id == project_id).order_by(Scene.index))
    )
    assert image.calls == 3
    assert scenes[0].image_hash != old_hashes[scenes[0].id]
    assert scenes[1].image_hash == old_hashes[scenes[1].id]
    project = db.get(Project, project_id)
    assert project.status == ProjectStatus.AWAITING_REVIEW
    project.review_approved = True
    project.status = ProjectStatus.QUEUED
    db.commit()
    db.close()

    await instance.process(project_id)
    db = SessionLocal()
    project = db.get(Project, project_id)
    assert project is not None
    assert project.status == ProjectStatus.COMPLETED
    assert image.calls == 3  # la escena no modificada se reutilizó de caché
    assert tts.calls == 2
    assert animator.calls == 2
    assert project.final_video_path and Path(project.final_video_path).exists()
    assert project.duration_seconds and project.duration_seconds > 0
    scenes = list(db.scalars(select(Scene).where(Scene.project_id == project_id)))
    assert all(scene.status == SceneStatus.RENDERED for scene in scenes)
    db.close()


@pytest.mark.asyncio
async def test_valid_image_on_disk_is_never_regenerated(
    orchestrator: tuple[Orchestrator, FakeTTS, FakeImage, FakeAnimator],
) -> None:
    """Un hash obsoleto no dispara Cloudflare si el PNG sigue en disco."""

    instance, _tts, image, _animator = orchestrator
    db = SessionLocal()
    project = _create_project(db, pause=True)
    project_id = project.id
    db.close()

    await instance.process(project_id)
    db = SessionLocal()
    project = db.get(Project, project_id)
    scenes = list(
        db.scalars(select(Scene).where(Scene.project_id == project_id))
    )
    assert image.calls == 2
    scenes[0].image_hash = "hash-obsoleto"
    project.review_approved = True
    project.status = ProjectStatus.QUEUED
    db.commit()
    db.close()

    await instance.process(project_id)
    db = SessionLocal()
    project = db.get(Project, project_id)
    assert project is not None
    assert project.status == ProjectStatus.COMPLETED
    assert image.calls == 2
    db.close()


@pytest.mark.asyncio
async def test_short_reuses_long_image_when_prompt_is_not_distinct(
    orchestrator: tuple[Orchestrator, FakeTTS, FakeImage, FakeAnimator],
) -> None:
    """Un Short con el mismo PROMPT reutiliza la imagen sin gastar neuronas."""

    instance, _tts, image, _animator = orchestrator
    script = (
        "PROMPT: A single candle in the dark, black ink\n"
        "TEXTO: La luz vence a la oscuridad desde el primer instante.\n\n"
        "[SHORT]\n"
        "PROMPT: A single candle in the dark, black ink\n"
        "TEXTO: Hay una promesa que ninguna noche puede apagar.\n"
        "[/SHORT]"
    )
    db = SessionLocal()
    project = _create_project(db, pause=False, generate_short=True, script=script)
    project_id = project.id
    db.close()

    await instance.process(project_id)

    db = SessionLocal()
    project = db.get(Project, project_id)
    assert project is not None
    assert project.status == ProjectStatus.COMPLETED
    assert image.calls == 1
    scenes = list(db.scalars(select(Scene).where(Scene.project_id == project_id)))
    short_scene = next(scene for scene in scenes if scene.is_short)
    assert short_scene.image_16x9_path
    assert short_scene.image_9x16_path
    assert Path(short_scene.image_16x9_path).exists()
    assert Path(short_scene.image_9x16_path).exists()
    # La imagen reutilizada se recorta full-bleed, sin barras blancas.
    with Image.open(short_scene.image_16x9_path) as long_image:
        expected = ImageOps.fit(
            long_image.convert("RGB"),
            (1080, 1920),
            method=Image.Resampling.LANCZOS,
        )
    with Image.open(short_scene.image_9x16_path) as vertical:
        assert vertical.size == (1080, 1920)
        assert np.array_equal(
            np.asarray(vertical.convert("RGB")),
            np.asarray(expected),
        )
    db.close()


@pytest.mark.asyncio
async def test_pause_and_resume(
    orchestrator: tuple[Orchestrator, FakeTTS, FakeImage, FakeAnimator],
) -> None:
    instance, _tts, _image, _animator = orchestrator
    db = SessionLocal()
    project = _create_project(db, pause=False)
    project.is_paused = True
    project.status = ProjectStatus.QUEUED
    db.commit()
    project_id = project.id
    db.close()

    await instance.process(project_id)
    db = SessionLocal()
    project = db.get(Project, project_id)
    assert project.status == ProjectStatus.PAUSED
    assert project.current_stage == "Pausado"
    project.is_paused = False
    project.status = ProjectStatus.QUEUED
    db.commit()
    db.close()

    await instance.process(project_id)
    db = SessionLocal()
    project = db.get(Project, project_id)
    assert project.status == ProjectStatus.COMPLETED
    db.close()


@pytest.mark.asyncio
async def test_cancellation(
    orchestrator: tuple[Orchestrator, FakeTTS, FakeImage, FakeAnimator],
) -> None:
    instance, _tts, _image, _animator = orchestrator
    db = SessionLocal()
    project = _create_project(db)
    project.cancel_requested = True
    project.status = ProjectStatus.QUEUED
    db.commit()
    project_id = project.id
    db.close()
    await instance.process(project_id)
    db = SessionLocal()
    project = db.get(Project, project_id)
    assert project.status == ProjectStatus.CANCELLED
    db.close()


@pytest.mark.asyncio
async def test_generates_short_with_burned_subtitles_and_closing(
    orchestrator: tuple[Orchestrator, FakeTTS, FakeImage, FakeAnimator],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance, _tts, _image, _animator = orchestrator
    recorded_parchment_flags: list[bool | None] = []
    original_build_clip = FFmpegEngine.build_clip

    async def spy_build_clip(self, *args: Any, **kwargs: Any) -> Path:
        recorded_parchment_flags.append(kwargs.get("use_parchment"))
        return await original_build_clip(self, *args, **kwargs)

    monkeypatch.setattr(FFmpegEngine, "build_clip", spy_build_clip)
    db = SessionLocal()
    script = (
        "PROMPT: A lamp in the darkness, black ink\n"
        "TEXTO: La luz vence a la oscuridad desde el primer instante.\n\n"
        "[SHORT]\n"
        "PROMPT: A single candle, black ink\n"
        "TEXTO: Hay una promesa que ninguna noche puede apagar.\n"
        "[/SHORT]"
    )
    project = _create_project(db, pause=False, generate_short=True, script=script)
    project_id = project.id
    db.close()

    await instance.process(project_id)

    db = SessionLocal()
    project = db.get(Project, project_id)
    assert project is not None
    assert project.status == ProjectStatus.COMPLETED
    assert project.short_video_path and Path(project.short_video_path).exists()
    media = await probe_media(Path(project.short_video_path))
    video = next(
        stream for stream in media["streams"] if stream["codec_type"] == "video"
    )
    assert video["width"] == 1080
    assert video["height"] == 1920
    assert any(stream["codec_type"] == "audio" for stream in media["streams"])
    # Escena del Short (1 s) + tarjeta de cierre (3 s).
    assert float(media["format"]["duration"]) >= 3.9
    # El orquestador propaga siempre la configuración global (por defecto False).
    assert recorded_parchment_flags
    assert all(flag is False for flag in recorded_parchment_flags)
    scenes = list(db.scalars(select(Scene).where(Scene.project_id == project_id)))
    short_scene = next(scene for scene in scenes if scene.is_short)
    assert short_scene.short_clip_path and Path(short_scene.short_clip_path).exists()
    assert short_scene.short_animation_path and Path(short_scene.short_animation_path).exists()
    db.close()


@pytest.mark.asyncio
async def test_update_scene_invalidates_text_cache(
    orchestrator: tuple[Orchestrator, FakeTTS, FakeImage, FakeAnimator],
) -> None:
    instance, _tts, _image, _animator = orchestrator
    db = SessionLocal()
    project = _create_project(db, pause=True)
    db.close()
    await instance.process(project.id)
    db = SessionLocal()
    scene = db.scalar(select(Scene).where(Scene.project_id == project.id).order_by(Scene.index))
    assert scene is not None
    old_audio = scene.audio_path
    await instance.update_scene(scene.id, text="Nueva narración completamente distinta.")
    db.close()
    db = SessionLocal()
    scene = db.get(Scene, scene.id)
    assert scene is not None
    assert scene.audio_path is None
    assert scene.audio_hash == ""
    assert old_audio and not Path(old_audio).exists()
    db.close()
