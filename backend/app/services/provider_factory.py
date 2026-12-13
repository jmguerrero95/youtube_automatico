"""Fábrica de proveedores y motores a partir de la configuración efectiva."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from ..config import Settings
from ..pipeline.animator import WhiteboardAnimator
from ..pipeline.deps import PipelineDeps
from ..pipeline.ffmpeg_engine import FFmpegEngine
from ..providers.base import (
    FallbackImageProvider,
    FallbackTTSProvider,
    ImageProvider,
    TTSProvider,
)
from ..providers.cloudflare_provider import CloudflareImageProvider
from ..providers.edge_tts_provider import EdgeTTSProvider
from ..providers.piper_tts_provider import PiperTTSProvider
from ..providers.pollinations_provider import PollinationsImageProvider
from .settings_service import EffectiveConfig, load_effective_config


def _build_tts(config: EffectiveConfig, settings: Settings) -> TTSProvider:
    """Construye edge-tts y, si está disponible, Piper como respaldo."""

    primary = EdgeTTSProvider(
        ffmpeg_bin=settings.ffmpeg_bin,
        ffprobe_bin=settings.ffprobe_bin,
        max_retries=settings.max_retries,
        retry_base_delay=settings.retry_base_delay,
    )
    if config.piper_available:
        fallback = PiperTTSProvider(
            config.piper_bin,
            config.piper_model,
            ffmpeg_bin=settings.ffmpeg_bin,
            ffprobe_bin=settings.ffprobe_bin,
        )
        return FallbackTTSProvider(primary, fallback)
    return primary


def _build_image(
    config: EffectiveConfig,
    settings: Settings,
    on_cloudflare_image: Callable[[], None] | None,
) -> ImageProvider:
    """Construye el proveedor principal y su respaldo."""

    cloudflare = CloudflareImageProvider(
        config.cf_account_id,
        config.cf_api_token,
        steps=config.cloudflare_steps,
        neuron_cost=config.neurons_per_image,
        max_retries=config.max_retries,
        retry_base_delay=config.retry_base_delay,
        on_image_generated=on_cloudflare_image,
    )
    pollinations = PollinationsImageProvider(
        config.pollinations_token,
        model=config.pollinations_model,
        max_retries=config.max_retries,
        retry_base_delay=config.retry_base_delay,
    )
    if config.image_provider == "pollinations":
        if config.cf_account_id and config.cf_api_token:
            return FallbackImageProvider(pollinations, cloudflare)
        return pollinations
    if not (config.cf_account_id and config.cf_api_token):
        # Sin credenciales de Cloudflare no tiene sentido intentar la petición:
        # se usa Pollinations anónimo o autenticado como proveedor efectivo.
        return pollinations
    combined = FallbackImageProvider(cloudflare, pollinations)
    combined.neuron_cost = cloudflare.neuron_cost
    return combined


def build_pipeline_deps(
    db: Session,
    settings: Settings,
    *,
    on_cloudflare_image: Callable[[], None] | None = None,
) -> PipelineDeps:
    """Crea todos los motores para una ejecución del pipeline.

    Args:
        db: Sesión SQLAlchemy para leer configuración.
        settings: Configuración base.
        on_cloudflare_image: Callback para registrar consumo de neuronas.

    Returns:
        Dependencias listas para el orquestador.
    """

    config = load_effective_config(db, settings)
    return PipelineDeps(
        tts=_build_tts(config, settings),
        image=_build_image(config, settings, on_cloudflare_image),
        animator=WhiteboardAnimator(
            settings.whiteboard_bin,
            ffmpeg_bin=settings.ffmpeg_bin,
            timeout=settings.animator_timeout,
            quality=settings.animator_quality,
        ),
        ffmpeg=FFmpegEngine(
            ffmpeg_bin=settings.ffmpeg_bin,
            ffprobe_bin=settings.ffprobe_bin,
            timeout=settings.ffmpeg_timeout,
            music_volume=config.music_volume,
        ),
    )
