"""Fábrica de proveedores y motores a partir de la configuración efectiva."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from ..config import Settings
from ..pipeline.animator import DrawingHandAnimator
from ..pipeline.deps import PipelineDeps
from ..pipeline.ffmpeg_engine import FFmpegEngine
from ..providers.base import (
    FallbackImageProvider,
    FallbackTTSProvider,
    ImageProvider,
    ProviderUnavailableError,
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
    """Construye el proveedor principal y su respaldo.

    Reglas estrictas de proveedor:

    1. Si ``image_provider == "pollinations"`` es obligatorio un
       ``pollinations_token`` configurado; de lo contrario se lanza
       ``ProviderUnavailableError`` indicando al usuario que configure sus
       credenciales en el dashboard.

    2. Si ``image_provider == "cloudflare"`` y faltan las credenciales
       ``cf_account_id`` / ``cf_api_token``, se lanza
       ``ProviderUnavailableError`` con un mensaje claro para que el usuario
       introduzca su Account ID y API Token gratuitos de Cloudflare Workers AI.

    3. Si ``image_provider`` es otro valor (por defecto ``"cloudflare"``) y no
       hay credenciales, se falla temprano en lugar de caer de forma silenciosa
       a Pollinations anónimo (prohibido por la marca de agua).

    Returns:
        Proveedor de imágenes listo para usar.
    """

    # --- Pollinations: requiere token explícito ---
    if config.image_provider == "pollinations":
        if not config.pollinations_token:
            raise ProviderUnavailableError(
                "Para usar Pollinations como proveedor de imágenes debes configurar "
                "POLLINATIONS_TOKEN en el panel de Configuración. El acceso anónimo está "
                "prohibido porque la API imprime siempre la marca de agua "
                "\"pollinations.ai\". Obtén tu token gratuito en enter.pollinations.ai."
            )
        # Usa Pollinations autenticado con token
        pollinations = PollinationsImageProvider(
            config.pollinations_token,
            model=config.pollinations_model,
            max_retries=config.max_retries,
            retry_base_delay=config.retry_base_delay,
        )
        return pollinations

    # --- Cloudflare: requiere credenciales ---
    if config.image_provider == "cloudflare":
        if not (config.cf_account_id and config.cf_api_token):
            raise ProviderUnavailableError(
                "Configura tu Account ID y API Token gratuitos de Cloudflare Workers AI "
                "en Configuración para generar imágenes sin marca de agua. "
                "Sin credenciales, el proveedor está desactivado."
            )
        cloudflare = CloudflareImageProvider(
            config.cf_account_id,
            config.cf_api_token,
            steps=config.cloudflare_steps,
            neuron_cost=config.neurons_per_image,
            max_retries=config.max_retries,
            retry_base_delay=config.retry_base_delay,
            on_image_generated=on_cloudflare_image,
        )
        return cloudflare

    # --- Proveedor por defecto (cloudflare) sin credenciales: error explícito ---
    raise ProviderUnavailableError(
        "No hay proveedor de imágenes activo. Configura Cloudflare Workers AI "
        "en Configuración (Account ID + API Token) o activa Pollinations con token."
    )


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
