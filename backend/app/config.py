"""Configuración central de Católico Video Studio.

La configuración se compone de variables de entorno (o archivo ``.env``) y de
valores sobrescritos desde la base de datos por el módulo
``app.services.settings_service``. Las rutas siempre viven dentro del
directorio de datos para mantener el despliegue aislado.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

# Coste real de FLUX.1 Schnell en 1024x1024. Cloudflare factura cuatro tiles
# de 512x512 y el consumo escala linealmente con los pasos de inferencia.
FLUX_NEURON_BASE = 19.2
FLUX_NEURON_PER_STEP = 38.4


def neurons_for_steps(steps: int) -> int:
    """Devuelve las neuronas reales de FLUX.1 Schnell para ``steps``.

    La fórmula oficial para una imagen 1024x1024 (4 tiles de 512x512) es
    ``round(19.2 + steps * 38.4)``: 173 con 4 pasos, 134 con 3 y 96 con 2.
    """

    return int(round(FLUX_NEURON_BASE + max(1, int(steps)) * FLUX_NEURON_PER_STEP))


DEFAULT_VISUAL_STYLE = (
    "clean 2D European ligne claire storybook illustration, crisp thin dark-brown "
    "ink outlines, complete well-proportioned human figures with clear complete "
    "heads and faces, simple uncluttered scene with 1 to 3 distinct characters, "
    "flat warm pastel and earthy watercolor colors, bright airy daylight lighting, "
    "full-scene background, wide-angle medium shot with generous headroom, simple "
    "clean sacred and architectural shapes, no missing heads, no incomplete bodies, "
    "no random crowns, no 3D render, no photorealism, no text, no watermark"
)


class Settings(BaseSettings):
    """Configuración de la aplicación basada en entorno.

    Attributes:
        data_dir: Directorio raíz persistente (SQLite, activos y entregables).
        database_url: URL SQLAlchemy opcional. Por defecto usa SQLite dentro de
            ``data_dir``.
        frontend_dist: Directorio del build de React servido por FastAPI.
        default_voice: Voz por defecto de edge-tts.
        default_rate: Velocidad por defecto de la voz (por ejemplo ``-4%``).
        visual_style: Sufijo de estilo añadido a todos los prompts de imagen.
        cf_account_id: Account ID de Cloudflare Workers AI.
        cf_api_token: API token de Cloudflare (nunca se devuelve al frontend).
        image_provider: ``cloudflare`` o ``pollinations``.
        pollinations_token: Token de respaldo para Pollinations.
        music_volume: Volumen relativo de la música de fondo.
        short_closing_text: Texto de la tarjeta final de los Shorts.
        worker_enabled: Permite desactivar el worker en pruebas.
        whiteboard_bin: **Deprecado**. El motor propio ``DrawingHandAnimator``
            sustituyó a whiteboard-animator; se conserva solo para aceptar
            variables ``WHITEBOARD_BIN`` existentes sin romper despliegues.
        ffmpeg_bin: Ejecutable de FFmpeg.
        ffprobe_bin: Ejecutable de ffprobe.
        piper_bin: Ejecutable opcional de Piper TTS.
        piper_model: Modelo ONNX opcional de Piper.
        animator_timeout: Timeout máximo de una animación en segundos.
        ffmpeg_timeout: Timeout máximo de un render FFmpeg en segundos.
        cloudflare_steps: Pasos de inferencia de FLUX.1 Schnell (4 por defecto).
        neurons_per_image: Coste real de una imagen FLUX.1 Schnell. Se deriva
            automáticamente de ``cloudflare_steps``.
        daily_neuron_limit: Límite gratuito diario de Cloudflare.
        max_retries: Reintentos de proveedores HTTP.
        retry_base_delay: Base del backoff exponencial en segundos.
        cors_origins: Orígenes permitidos en desarrollo (separados por coma).
        max_upload_mb: Tamaño máximo de un activo subido.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Católico Video Studio"
    app_version: str = "1.0.0"
    data_dir: Path = Field(default=PROJECT_ROOT / "data")
    database_url: str | None = None
    frontend_dist: Path = Field(default=PROJECT_ROOT / "frontend" / "dist")

    default_voice: str = "es-CO-GonzaloNeural"
    default_rate: str = "-4%"
    visual_style: str = DEFAULT_VISUAL_STYLE
    image_provider: str = "cloudflare"
    cf_account_id: str = ""
    cf_api_token: str = ""
    pollinations_token: str = ""
    pollinations_model: str = "black-forest-labs/flux.1-schnell"
    music_volume: float = 0.09
    short_closing_text: str = (
        "Historia completa en el vídeo relacionado aquí abajo ↓"
    )
    short_closing_duration: float = 3.0
    review_default: bool = True

    worker_enabled: bool = True
    worker_poll_interval: float = 1.0

    # Deprecado: se mantiene para compatibilidad con entornos que aún definan
    # WHITEBOARD_BIN. El pipeline usa DrawingHandAnimator.
    whiteboard_bin: str = "whiteboard-animate"
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    piper_bin: str = "piper"
    piper_model: str = ""
    animator_timeout: float = 900.0
    ffmpeg_timeout: float = 1800.0
    animator_quality: str = "medium"

    cloudflare_steps: int = 4
    neurons_per_image: int = 173
    daily_neuron_limit: int = 10_000
    max_retries: int = 3
    retry_base_delay: float = 1.0

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"
    max_upload_mb: int = 200
    word_rate_per_minute: int = 148
    minimum_video_seconds: float = 570.0
    quote_silent_duration: float = 4.5
    use_parchment: bool = False

    @field_validator("data_dir", "frontend_dist", mode="before")
    @classmethod
    def _expand_path(cls, value: str | Path) -> Path:
        """Expande ``~`` y convierte cadenas a ``Path`` absoluto."""

        path = Path(value).expanduser()
        return path if path.is_absolute() else (Path.cwd() / path).resolve()

    @field_validator("image_provider")
    @classmethod
    def _validate_provider(cls, value: str) -> str:
        """Valida el proveedor de imágenes configurado."""

        normalized = value.strip().lower()
        allowed = {"cloudflare", "pollinations"}
        if normalized not in allowed:
            raise ValueError(f"Proveedor de imágenes no soportado: {value}")
        return normalized

    @field_validator("music_volume")
    @classmethod
    def _validate_volume(cls, value: float) -> float:
        """Mantiene el volumen de música en el rango seguro 0..1."""

        if not 0.0 <= value <= 1.0:
            raise ValueError("music_volume debe estar entre 0 y 1")
        return value

    @model_validator(mode="after")
    def _derive_neuron_cost(self) -> "Settings":
        """Mantiene ``neurons_per_image`` sincronizado con los pasos reales."""

        self.neurons_per_image = neurons_for_steps(self.cloudflare_steps)
        return self

    @property
    def resolved_database_url(self) -> str:
        """Devuelve la URL de base de datos efectiva.

        Returns:
            URL de SQLAlchemy, usando SQLite en ``data_dir`` si no se indicó
            otra.
        """

        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'studio.db').as_posix()}"

    @property
    def cors_origin_list(self) -> list[str]:
        """Devuelve los orígenes CORS como lista limpia."""

        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def default_parchment_path(self) -> Path:
        """Ruta del pergamino procedural integrado."""

        return self.data_dir / "assets" / "default_parchment.png"

    def ensure_directories(self) -> None:
        """Crea los directorios persistentes necesarios de forma idempotente."""

        directories = [
            self.data_dir,
            self.data_dir / "assets",
            self.data_dir / "assets" / "music",
            self.data_dir / "assets" / "parchment",
            self.data_dir / "assets" / "seal",
            self.data_dir / "projects",
            self.data_dir / "tmp",
        ]
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Devuelve la configuración global cacheada.

    Returns:
        Instancia única de :class:`Settings`.
    """

    settings = Settings()
    settings.ensure_directories()
    return settings


def reset_settings_cache() -> None:
    """Limpia la caché de configuración (usada por pruebas)."""

    get_settings.cache_clear()


def env_flag(name: str, default: bool = False) -> bool:
    """Lee una variable de entorno booleana.

    Args:
        name: Nombre de la variable.
        default: Valor si no está definida.

    Returns:
        Booleano interpretado.
    """

    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "si", "sí"}
