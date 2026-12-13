"""Proveedor TTS local opcional basado en el CLI de Piper."""

from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path
from typing import Any

from ..pipeline.subtitles import text_to_srt
from ..utils.media import probe_duration, run_command
from .base import ProviderError, ProviderUnavailableError, TTSProvider

logger = logging.getLogger(__name__)


class PiperTTSProvider(TTSProvider):
    """Sintetizador offline mediante Piper.

    Piper no genera marcas de tiempo, por lo que el SRT se distribuye de forma
    proporcional sobre la duración real del audio.
    """

    name = "piper"

    def __init__(
        self,
        binary: str,
        model_path: str,
        *,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        timeout: float = 300.0,
    ) -> None:
        """Configura el proveedor local.

        Args:
            binary: Ejecutable ``piper``.
            model_path: Ruta del modelo ONNX.
            ffmpeg_bin: FFmpeg para convertir WAV a MP3.
            ffprobe_bin: ffprobe para medir duración.
            timeout: Timeout del proceso.
        """

        self.binary = binary
        self.model_path = model_path
        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin
        self.timeout = timeout

    def _ensure_available(self) -> None:
        """Verifica binario y modelo antes de sintetizar."""

        if not shutil.which(self.binary) and not Path(self.binary).exists():
            raise ProviderUnavailableError(
                "Piper no está instalado. Configure piper_bin para usar el respaldo local."
            )
        if not self.model_path or not Path(self.model_path).exists():
            raise ProviderUnavailableError(
                "No hay modelo de Piper configurado (piper_model)."
            )

    async def synthesize(
        self,
        text: str,
        voice: str,
        rate: str,
        mp3_path: Path,
        srt_path: Path,
    ) -> None:
        """Sintetiza con Piper y crea un SRT proporcional."""

        self._ensure_available()
        if not text.strip():
            raise ProviderError("El texto para Piper está vacío")
        mp3_path.parent.mkdir(parents=True, exist_ok=True)
        srt_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix=".piper-", dir=str(mp3_path.parent)
        ) as tmp:
            wav_path = Path(tmp) / "speech.wav"
            try:
                await run_command(
                    [
                        self.binary,
                        "--model",
                        self.model_path,
                        "--output_file",
                        str(wav_path),
                    ],
                    timeout=self.timeout,
                    stdin_data=text.encode("utf-8"),
                )
            except Exception as exc:
                raise ProviderError(f"Piper falló: {exc}") from exc
            if not wav_path.exists() or wav_path.stat().st_size == 0:
                raise ProviderError("Piper no produjo audio")
            await run_command(
                [
                    self.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(wav_path),
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    str(mp3_path),
                ],
                timeout=self.timeout,
            )
        duration = await probe_duration(mp3_path, self.ffprobe_bin)
        text_to_srt(text, duration, srt_path)

    async def test_connection(self) -> dict[str, Any]:
        """Comprueba binario, modelo y una síntesis corta."""

        self._ensure_available()
        with tempfile.TemporaryDirectory(prefix="piper-test-") as tmp:
            mp3 = Path(tmp) / "test.mp3"
            srt = Path(tmp) / "test.srt"
            await self.synthesize("Prueba de Piper.", "", "", mp3, srt)
            return {
                "provider": self.name,
                "model": Path(self.model_path).name,
                "audio_bytes": mp3.stat().st_size,
            }
