"""Dependencias inyectables del pipeline."""

from __future__ import annotations

from dataclasses import dataclass

from ..providers.base import ImageProvider, TTSProvider
from .animator import DrawingHandAnimator
from .ffmpeg_engine import FFmpegEngine


@dataclass
class PipelineDeps:
    """Conjunto de motores usados por el orquestador."""

    tts: TTSProvider
    image: ImageProvider
    animator: DrawingHandAnimator
    ffmpeg: FFmpegEngine

    async def aclose(self) -> None:
        """Cierra clientes HTTP de los proveedores si los exponen."""

        for provider in (self.tts, self.image):
            close = getattr(provider, "aclose", None)
            if close is not None:
                await close()
            for attribute in ("primary", "fallback"):
                nested = getattr(provider, attribute, None)
                if nested is not None:
                    nested_close = getattr(nested, "aclose", None)
                    if nested_close is not None:
                        await nested_close()
