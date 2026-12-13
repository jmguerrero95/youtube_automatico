"""Unificación de subtítulos SRT y capítulos de YouTube."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Sequence

SINGLE_TIME_RE = re.compile(
    r"^(?P<h>\d{2}):(?P<m>\d{2}):(?P<s>\d{2}),(?P<ms>\d{3})$"
)
SRT_BLOCK_RE = re.compile(
    r"\d+\s*\n(?P<start>\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*"
    r"(?P<end>\d{2}:\d{2}:\d{2},\d{3})\s*\n(?P<text>.*?)(?=\n\s*\n|\Z)",
    re.DOTALL,
)


def parse_timestamp(value: str) -> int:
    """Convierte ``HH:MM:SS,mmm`` a milisegundos.

    Args:
        value: Marca temporal SRT.

    Returns:
        Milisegundos enteros.
    """

    match = SINGLE_TIME_RE.match(value.strip())
    if not match:
        raise ValueError(f"Marca temporal SRT inválida: {value!r}")
    groups = match.groupdict()
    hours = int(groups["h"])
    minutes = int(groups["m"])
    seconds = int(groups["s"])
    millis = int(groups["ms"])
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def format_timestamp(milliseconds: int) -> str:
    """Convierte milisegundos a ``HH:MM:SS,mmm``.

    Args:
        milliseconds: Valor en milisegundos (se recorta a cero).

    Returns:
        Marca temporal SRT.
    """

    value = max(0, int(round(milliseconds)))
    hours, remainder = divmod(value, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def shift_srt(content: str, offset_seconds: float) -> str:
    """Desplaza todos los tiempos de un SRT.

    Args:
        content: Contenido SRT original.
        offset_seconds: Desplazamiento acumulado en segundos.

    Returns:
        SRT desplazado y renumerado desde 1.
    """

    offset_ms = int(round(offset_seconds * 1000))
    blocks: list[str] = []
    for counter, match in enumerate(SRT_BLOCK_RE.finditer(content.strip()), start=1):
        start_ms = parse_timestamp(match.group("start")) + offset_ms
        end_ms = parse_timestamp(match.group("end")) + offset_ms
        if end_ms <= start_ms:
            end_ms = start_ms + 250
        text = match.group("text").strip()
        blocks.append(
            f"{counter}\n{format_timestamp(start_ms)} --> "
            f"{format_timestamp(end_ms)}\n{text}\n"
        )
    return "\n".join(blocks).strip() + ("\n" if blocks else "")


def merge_srt_files(
    entries: Iterable[tuple[Path, float]],
    output_path: Path,
) -> Path:
    """Une varios SRT aplicando offsets acumulados exactos.

    Args:
        entries: Iterable de ``(ruta_srt, offset_segundos)``.
        output_path: Ruta del SRT maestro.

    Returns:
        Ruta escrita.
    """

    output_path.parent.mkdir(parents=True, exist_ok=True)
    all_blocks: list[str] = []
    counter = 1
    for path, offset in entries:
        if not path.exists():
            continue
        content = path.read_text(encoding="utf-8-sig").strip()
        if not content:
            continue
        offset_ms = int(round(offset * 1000))
        for match in SRT_BLOCK_RE.finditer(content):
            start_ms = parse_timestamp(match.group("start")) + offset_ms
            end_ms = parse_timestamp(match.group("end")) + offset_ms
            if end_ms <= start_ms:
                end_ms = start_ms + 250
            text = match.group("text").strip()
            all_blocks.append(
                f"{counter}\n{format_timestamp(start_ms)} --> "
                f"{format_timestamp(end_ms)}\n{text}\n"
            )
            counter += 1
    output_path.write_text("\n".join(all_blocks).strip() + "\n", encoding="utf-8")
    return output_path


def split_caption_text(text: str, max_chars: int = 76) -> list[str]:
    """Divide un texto en líneas de subtítulo legibles.

    Args:
        text: Texto de la escena.
        max_chars: Longitud orientativa por bloque.

    Returns:
        Lista de bloques no vacíos.
    """

    normalized = re.sub(r"\s+", " ", text).strip()
    if not normalized:
        return []
    sentences = re.split(r"(?<=[.!?;:])\s+", normalized)
    chunks: list[str] = []
    for sentence in sentences:
        candidate = sentence.strip()
        if not candidate:
            continue
        if len(candidate) <= max_chars:
            chunks.append(candidate)
            continue
        line = ""
        for word in candidate.split():
            if line and len(f"{line} {word}") > max_chars:
                chunks.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        if line:
            chunks.append(line)
    return chunks


def text_to_srt(text: str, duration_seconds: float, output_path: Path) -> Path:
    """Genera un SRT proporcional para audio sin marcas de palabras.

    Se usa para citas silenciosas, Piper y como respaldo de edge-tts.

    Args:
        text: Texto a subtitular.
        duration_seconds: Duración total del audio.
        output_path: Archivo SRT de salida.

    Returns:
        Ruta escrita.
    """

    output_path.parent.mkdir(parents=True, exist_ok=True)
    chunks = split_caption_text(text)
    if not chunks or duration_seconds <= 0:
        output_path.write_text("", encoding="utf-8")
        return output_path
    total_ms = max(500, int(round(duration_seconds * 1000)))
    weights = [max(1, len(chunk)) for chunk in chunks]
    weight_sum = sum(weights)
    cursor = 0
    blocks: list[str] = []
    for index, (chunk, weight) in enumerate(zip(chunks, weights, strict=True), start=1):
        duration = max(350, int(total_ms * weight / weight_sum))
        start = cursor
        end = min(total_ms, start + duration)
        if index == len(chunks):
            end = total_ms
        if end <= start:
            end = start + 350
        blocks.append(
            f"{index}\n{format_timestamp(start)} --> {format_timestamp(end)}\n{chunk}\n"
        )
        cursor = end
    output_path.write_text("\n".join(blocks).strip() + "\n", encoding="utf-8")
    return output_path


def seconds_to_youtube_timestamp(seconds: float) -> str:
    """Formatea un timestamp para la descripción de YouTube.

    Args:
        seconds: Segundos desde el inicio.

    Returns:
        ``MM:SS`` o ``H:MM:SS`` para vídeos de más de una hora.
    """

    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def build_timestamps(
    chapters: Sequence[tuple[str, int]],
    scene_offsets: Sequence[float],
    output_path: Path,
) -> Path:
    """Construye el archivo de capítulos de YouTube.

    Args:
        chapters: Pares ``(título, índice_de_escena)``.
        scene_offsets: Segundos de inicio de cada escena (índice 0 = escena 1).
        output_path: Archivo de salida.

    Returns:
        Ruta escrita.
    """

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if not chapters or chapters[0][1] > 1:
        lines.append("00:00 Introducción")
    seen: set[str] = set()
    for title, scene_index in chapters:
        if not title.strip():
            continue
        offset_index = max(0, scene_index - 1)
        seconds = (
            scene_offsets[offset_index]
            if offset_index < len(scene_offsets)
            else 0.0
        )
        timestamp = seconds_to_youtube_timestamp(seconds)
        line = f"{timestamp} {title.strip()}"
        if line in seen:
            continue
        seen.add(line)
        lines.append(line)
    if not lines:
        lines.append("00:00 Introducción")
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path
