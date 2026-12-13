"""Proveedor TTS basado en edge-tts (gratuito, sin API key)."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import edge_tts

from ..pipeline.subtitles import (
    format_timestamp,
    merge_srt_files,
    text_to_srt,
)
from ..utils.media import probe_duration, run_command
from .base import ProviderError, TTSProvider

logger = logging.getLogger(__name__)

RATE_RE = re.compile(r"^[+-]\d+%$")


@dataclass
class WordBoundary:
    """Palabra con tiempos absolutos en segundos."""

    start: float
    end: float
    text: str


def normalize_rate(rate: str) -> str:
    """Normaliza la velocidad al formato exigido por edge-tts.

    Args:
        rate: Cadena como ``-4%``, ``+10%`` o ``4%``.

    Returns:
        Cadena con signo.

    Raises:
        ValueError: Si el formato es inválido.
    """

    value = (rate or "+0%").strip()
    if not value.endswith("%"):
        value += "%"
    if not value.startswith(("+", "-")):
        value = f"+{value}"
    if not RATE_RE.match(value):
        raise ValueError(f"Velocidad de voz inválida: {rate}")
    return value


def split_text(text: str, max_chars: int = 2400) -> list[str]:
    """Divide narraciones largas en bloques seguros para edge-tts.

    Args:
        text: Narración completa.
        max_chars: Tamaño máximo por bloque.

    Returns:
        Bloques no vacíos.
    """

    normalized = re.sub(r"\s+", " ", text).strip()
    if len(normalized) <= max_chars:
        return [normalized] if normalized else []
    sentences = re.split(r"(?<=[.!?])\s+", normalized)
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if not sentence:
            continue
        candidate = f"{current} {sentence}".strip()
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            while len(sentence) > max_chars:
                chunks.append(sentence[:max_chars].strip())
                sentence = sentence[max_chars:]
            current = sentence
    if current:
        chunks.append(current)
    return chunks


def srt_from_words(words: list[WordBoundary], max_chars: int = 76) -> str:
    """Construye SRT agrupando palabras por longitud y duración.

    Args:
        words: Palabras con marcas temporales.
        max_chars: Longitud máxima de cada bloque.

    Returns:
        Contenido SRT.
    """

    if not words:
        return ""
    blocks: list[str] = []
    group: list[WordBoundary] = []

    def flush() -> None:
        if not group:
            return
        text = " ".join(word.text for word in group).strip()
        start = group[0].start
        end = max(word.end for word in group)
        if end <= start:
            end = start + 0.35
        blocks.append(
            f"{len(blocks) + 1}\n"
            f"{format_timestamp(int(start * 1000))} --> "
            f"{format_timestamp(int(end * 1000))}\n{text}\n"
        )
        group.clear()

    for word in words:
        candidate_length = len(" ".join([*(w.text for w in group), word.text]))
        too_long = candidate_length > max_chars
        too_slow = bool(group) and word.end - group[0].start > 4.5
        gap = bool(group) and word.start - group[-1].end > 0.9
        if too_long or too_slow or gap:
            flush()
        group.append(word)
    flush()
    return "\n".join(blocks).strip() + ("\n" if blocks else "")


class EdgeTTSProvider(TTSProvider):
    """Sintetizador edge-tts con reintentos, chunks y SRT propio."""

    name = "edge-tts"

    def __init__(
        self,
        *,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        max_retries: int = 3,
        retry_base_delay: float = 1.0,
        timeout: float = 180.0,
    ) -> None:
        """Configura el proveedor.

        Args:
            ffmpeg_bin: FFmpeg para unir chunks.
            ffprobe_bin: ffprobe para medir duraciones.
            max_retries: Intentos por bloque.
            retry_base_delay: Base de backoff.
            timeout: Timeout por bloque en segundos.
        """

        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.timeout = timeout

    async def synthesize(
        self,
        text: str,
        voice: str,
        rate: str,
        mp3_path: Path,
        srt_path: Path,
    ) -> None:
        """Genera MP3 y SRT con offsets exactos entre bloques."""

        if not text.strip():
            raise ProviderError("El texto para TTS está vacío")
        normalized_rate = normalize_rate(rate)
        mp3_path.parent.mkdir(parents=True, exist_ok=True)
        srt_path.parent.mkdir(parents=True, exist_ok=True)
        chunks = split_text(text)
        if not chunks:
            raise ProviderError("No hay texto sintetizable")

        with tempfile.TemporaryDirectory(
            prefix=".edge-tts-", dir=str(mp3_path.parent)
        ) as tmp:
            tmp_dir = Path(tmp)
            audio_parts: list[Path] = []
            srt_parts: list[tuple[Path, float]] = []
            offset = 0.0
            for index, chunk in enumerate(chunks):
                chunk_mp3 = tmp_dir / f"chunk_{index:03d}.mp3"
                words = await self._synthesize_chunk(
                    chunk, voice, normalized_rate, chunk_mp3
                )
                duration = await probe_duration(chunk_mp3, self.ffprobe_bin)
                chunk_srt = tmp_dir / f"chunk_{index:03d}.srt"
                content = srt_from_words(words)
                if content:
                    chunk_srt.write_text(content, encoding="utf-8")
                else:
                    text_to_srt(chunk, duration, chunk_srt)
                audio_parts.append(chunk_mp3)
                srt_parts.append((chunk_srt, offset))
                offset += duration

            if len(audio_parts) == 1:
                shutil.move(str(audio_parts[0]), str(mp3_path))
                merge_srt_files(srt_parts, srt_path)
            else:
                list_file = tmp_dir / "audio_concat.txt"
                list_file.write_text(
                    "\n".join(f"file '{part.as_posix()}'" for part in audio_parts)
                    + "\n",
                    encoding="utf-8",
                )
                await run_command(
                    [
                        self.ffmpeg_bin,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-f",
                        "concat",
                        "-safe",
                        "0",
                        "-i",
                        str(list_file),
                        "-c:a",
                        "libmp3lame",
                        "-b:a",
                        "192k",
                        str(mp3_path),
                    ],
                    timeout=self.timeout,
                )
                merge_srt_files(srt_parts, srt_path)

        if not mp3_path.exists() or mp3_path.stat().st_size == 0:
            raise ProviderError("edge-tts produjo un MP3 vacío")
        if not srt_path.exists():
            duration = await probe_duration(
                mp3_path, self.ffprobe_bin
            )
            text_to_srt(text, duration, srt_path)

    async def _synthesize_chunk(
        self,
        text: str,
        voice: str,
        rate: str,
        output_path: Path,
    ) -> list[WordBoundary]:
        """Sintetiza un bloque con reintentos exponenciales."""

        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                audio_data, words = await self._stream_chunk(text, voice, rate)
                if not audio_data:
                    raise ProviderError("edge-tts devolvió audio vacío")
                output_path.write_bytes(audio_data)
                return words
            except Exception as exc:  # edge-tts lanza errores de red variados
                last_error = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(self.retry_base_delay * (2 ** (attempt - 1)))
                    logger.warning(
                        "Reintento edge-tts %s/%s por: %s",
                        attempt,
                        self.max_retries,
                        exc,
                    )
        raise ProviderError(f"edge-tts falló tras {self.max_retries} intentos: {last_error}")

    async def _stream_chunk(
        self, text: str, voice: str, rate: str
    ) -> tuple[bytes, list[WordBoundary]]:
        """Consume un stream de edge-tts y extrae audio + palabras."""

        communicate = edge_tts.Communicate(text, voice, rate=rate)
        audio = bytearray()
        words: list[WordBoundary] = []

        async def consume() -> None:
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    audio.extend(chunk["data"])
                elif chunk.get("type") == "WordBoundary":
                    offset = float(chunk.get("offset", 0))
                    duration = float(chunk.get("duration", 0))
                    word_text = str(chunk.get("text", "")).strip()
                    if word_text:
                        words.append(
                            WordBoundary(
                                start=offset / 10_000_000,
                                end=(offset + duration) / 10_000_000,
                                text=word_text,
                            )
                        )

        try:
            await asyncio.wait_for(consume(), timeout=self.timeout)
        except asyncio.TimeoutError as exc:
            raise ProviderError("edge-tts excedió el timeout") from exc
        return bytes(audio), words

    async def test_connection(self) -> dict[str, Any]:
        """Sintetiza una frase corta de prueba."""

        with tempfile.TemporaryDirectory(prefix="edge-test-") as tmp:
            mp3 = Path(tmp) / "test.mp3"
            srt = Path(tmp) / "test.srt"
            await self.synthesize(
                "Prueba de conexión de Católico Video Studio.",
                "es-CO-GonzaloNeural",
                "-4%",
                mp3,
                srt,
            )
            duration = await probe_duration(mp3, self.ffprobe_bin)
            return {
                "provider": self.name,
                "audio_bytes": mp3.stat().st_size,
                "duration": round(duration, 2),
            }
