"""Utilidades de procesos y multimedia compartidas."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import Any, Sequence

from ..config import get_settings

logger = logging.getLogger(__name__)


class MediaProcessError(RuntimeError):
    """Error controlado al ejecutar un proceso externo."""


async def run_command(
    command: Sequence[str],
    *,
    timeout: float,
    cwd: Path | None = None,
    stdin_data: bytes | None = None,
) -> tuple[str, str]:
    """Ejecuta un comando de forma asíncrona con timeout.

    Args:
        command: Lista de argumentos; nunca se usa ``shell=True``.
        timeout: Segundos máximos de ejecución.
        cwd: Directorio de trabajo opcional.
        stdin_data: Datos opcionales enviados a stdin.

    Returns:
        Tupla ``(stdout, stderr)`` decodificada.

    Raises:
        MediaProcessError: Si el comando falla, no existe o excede el timeout.
    """

    executable = command[0]
    if not shutil.which(executable) and not Path(executable).exists():
        raise MediaProcessError(f"Ejecutable no encontrado: {executable}")

    logger.debug("Ejecutando: %s", " ".join(command))
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(cwd) if cwd else None,
            stdin=asyncio.subprocess.PIPE if stdin_data is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:  # pragma: no cover - depende del sistema
        raise MediaProcessError(f"No se pudo iniciar {executable}: {exc}") from exc

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            process.communicate(stdin_data), timeout=timeout
        )
    except asyncio.TimeoutError as exc:
        process.kill()
        await process.communicate()
        raise MediaProcessError(
            f"El comando excedió el timeout de {timeout:.0f}s: {executable}"
        ) from exc

    stdout = stdout_bytes.decode("utf-8", errors="replace")
    stderr = stderr_bytes.decode("utf-8", errors="replace")
    if process.returncode != 0:
        tail = stderr.strip().splitlines()[-12:]
        detail = "\n".join(tail)
        raise MediaProcessError(
            f"{executable} terminó con código {process.returncode}. {detail}"
        )
    return stdout, stderr


async def probe_media(path: Path, ffprobe_bin: str | None = None) -> dict[str, Any]:
    """Inspecciona un archivo multimedia con ffprobe.

    Args:
        path: Archivo a inspeccionar.
        ffprobe_bin: Ejecutable de ffprobe; usa configuración por defecto.

    Returns:
        Diccionario JSON de ffprobe.

    Raises:
        MediaProcessError: Si ffprobe falla.
    """

    if not path.exists() or path.stat().st_size == 0:
        raise MediaProcessError(f"Archivo multimedia inexistente o vacío: {path}")
    binary = ffprobe_bin or get_settings().ffprobe_bin
    stdout, _ = await run_command(
        [
            binary,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout=60,
    )
    return json.loads(stdout)


async def probe_duration(path: Path, ffprobe_bin: str | None = None) -> float:
    """Mide la duración exacta de un archivo multimedia.

    Args:
        path: Archivo a medir.
        ffprobe_bin: Ejecutable de ffprobe.

    Returns:
        Duración en segundos.
    """

    data = await probe_media(path, ffprobe_bin)
    duration = data.get("format", {}).get("duration")
    if duration is None:
        for stream in data.get("streams", []):
            if stream.get("duration") is not None:
                duration = stream["duration"]
                break
    if duration is None:
        raise MediaProcessError(f"No se pudo determinar la duración de {path}")
    return float(duration)


def has_audio_stream(data: dict[str, Any]) -> bool:
    """Indica si un resultado de ffprobe contiene audio."""

    return any(stream.get("codec_type") == "audio" for stream in data.get("streams", []))


def has_video_stream(data: dict[str, Any]) -> bool:
    """Indica si un resultado de ffprobe contiene vídeo."""

    return any(stream.get("codec_type") == "video" for stream in data.get("streams", []))


def escape_filter_path(path: Path) -> str:
    """Escapa una ruta para usarla dentro de un filtro de FFmpeg.

    Args:
        path: Ruta absoluta.

    Returns:
        Ruta escapada compatible con ``subtitles=`` y ``movie=``.
    """

    value = path.resolve().as_posix()
    return (
        value.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


async def create_silence_audio(
    output_path: Path,
    duration: float,
    ffmpeg_bin: str | None = None,
) -> Path:
    """Genera un MP3 silencioso estéreo de duración exacta.

    Args:
        output_path: Archivo MP3 de salida.
        duration: Duración en segundos.
        ffmpeg_bin: Ejecutable de FFmpeg.

    Returns:
        Ruta generada.
    """

    binary = ffmpeg_bin or get_settings().ffmpeg_bin
    output_path.parent.mkdir(parents=True, exist_ok=True)
    await run_command(
        [
            binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=stereo",
            "-t",
            f"{max(0.1, duration):.3f}",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(output_path),
        ],
        timeout=120,
    )
    return output_path
