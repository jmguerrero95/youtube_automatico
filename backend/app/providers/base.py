"""Interfaces abstractas de proveedores TTS e imágenes."""

from __future__ import annotations

import abc
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class ProviderError(RuntimeError):
    """Error base de un proveedor externo."""


class ProviderUnavailableError(ProviderError):
    """El proveedor no está instalado o configurado."""


class ProviderQuotaError(ProviderError):
    """Se agotó la cuota gratuita del proveedor."""


class TTSProviderError(ProviderError):
    """Fallo al sintetizar voz."""


class ImageProviderError(ProviderError):
    """Fallo al generar una imagen."""


class TTSProvider(abc.ABC):
    """Interfaz común de motores de texto a voz.

    Todas las implementaciones deben producir un MP3 y un SRT sincronizado.
    """

    name: str = "tts"
    neuron_cost: int = 0

    @abc.abstractmethod
    async def synthesize(
        self,
        text: str,
        voice: str,
        rate: str,
        mp3_path: Path,
        srt_path: Path,
    ) -> None:
        """Sintetiza un texto y escribe audio + subtítulos.

        Args:
            text: Narración en español.
            voice: Identificador de voz.
            rate: Velocidad, por ejemplo ``-4%``.
            mp3_path: MP3 de salida.
            srt_path: SRT de salida.
        """

    @abc.abstractmethod
    async def test_connection(self) -> dict[str, Any]:
        """Comprueba que el motor puede sintetizar.

        Returns:
            Diccionario con detalles de la prueba.
        """


class ImageProvider(abc.ABC):
    """Interfaz común de generadores de ilustraciones."""

    name: str = "image"
    neuron_cost: int = 0

    @abc.abstractmethod
    async def generate(self, prompt: str) -> bytes:
        """Genera una imagen a partir de un prompt.

        Args:
            prompt: Descripción visual en inglés.

        Returns:
            Bytes PNG/JPEG de la imagen.
        """

    @abc.abstractmethod
    async def test_connection(self) -> dict[str, Any]:
        """Comprueba credenciales y conectividad.

        Returns:
            Diccionario con detalles de la prueba.
        """


class FallbackTTSProvider(TTSProvider):
    """Proveedor TTS que intenta un motor principal y luego uno local."""

    name = "fallback-tts"

    def __init__(self, primary: TTSProvider, fallback: TTSProvider) -> None:
        """Inicializa el enrutador.

        Args:
            primary: Motor principal (edge-tts).
            fallback: Motor local (Piper).
        """

        self.primary = primary
        self.fallback = fallback

    async def synthesize(
        self,
        text: str,
        voice: str,
        rate: str,
        mp3_path: Path,
        srt_path: Path,
    ) -> None:
        """Intenta el motor principal y recurre al respaldo ante error."""

        try:
            await self.primary.synthesize(text, voice, rate, mp3_path, srt_path)
            return
        except ProviderError as exc:
            logger.warning("TTS principal falló (%s); usando respaldo", exc)
        await self.fallback.synthesize(text, voice, rate, mp3_path, srt_path)

    async def test_connection(self) -> dict[str, Any]:
        """Prueba ambos motores y reporta el estado."""

        results: dict[str, Any] = {}
        for label, provider in (("primary", self.primary), ("fallback", self.fallback)):
            try:
                results[label] = {"ok": True, **(await provider.test_connection())}
            except ProviderError as exc:
                results[label] = {"ok": False, "message": str(exc)}
        return results


class FallbackImageProvider(ImageProvider):
    """Proveedor de imágenes con respaldo automático."""

    name = "fallback-image"

    def __init__(self, primary: ImageProvider, fallback: ImageProvider) -> None:
        """Inicializa el enrutador de imágenes.

        Args:
            primary: Proveedor principal.
            fallback: Proveedor de respaldo.
        """

        self.primary = primary
        self.fallback = fallback

    async def generate(self, prompt: str) -> bytes:
        """Genera con el proveedor principal o con el respaldo."""

        try:
            return await self.primary.generate(prompt)
        except ProviderError as exc:
            logger.warning("Proveedor de imágenes principal falló: %s", exc)
            return await self.fallback.generate(prompt)

    async def test_connection(self) -> dict[str, Any]:
        """Prueba ambos proveedores de imagen."""

        results: dict[str, Any] = {}
        for label, provider in (("primary", self.primary), ("fallback", self.fallback)):
            try:
                results[label] = {"ok": True, **(await provider.test_connection())}
            except ProviderError as exc:
                results[label] = {"ok": False, "message": str(exc)}
        return results
