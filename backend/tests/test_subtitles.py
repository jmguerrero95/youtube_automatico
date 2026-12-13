"""Pruebas de unificación de SRT y capítulos."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.pipeline.subtitles import (
    build_timestamps,
    format_timestamp,
    merge_srt_files,
    parse_timestamp,
    seconds_to_youtube_timestamp,
    shift_srt,
    split_caption_text,
    text_to_srt,
)

SAMPLE = """1
00:00:01,000 --> 00:00:02,500
Hola mundo

2
00:00:03,250 --> 00:00:04,000
Segunda línea
"""


def test_parse_and_format_timestamp() -> None:
    assert parse_timestamp("00:01:02,345") == 62_345
    assert format_timestamp(62_345) == "00:01:02,345"
    assert format_timestamp(-10) == "00:00:00,000"
    with pytest.raises(ValueError):
        parse_timestamp("invalido")


def test_shift_srt_precision() -> None:
    shifted = shift_srt(SAMPLE, 1.25)
    assert "00:00:02,250 --> 00:00:03,750" in shifted
    assert "00:00:04,500 --> 00:00:05,250" in shifted
    assert shifted.startswith("1\n")
    assert "2\n00:00:04,500" in shifted


def test_merge_srt_files_with_offsets(tmp_path: Path) -> None:
    first = tmp_path / "first.srt"
    second = tmp_path / "second.srt"
    first.write_text(SAMPLE, encoding="utf-8")
    second.write_text(
        "1\n00:00:00,500 --> 00:00:01,500\nOtra escena\n", encoding="utf-8"
    )
    output = tmp_path / "master.srt"
    merge_srt_files([(first, 0.0), (second, 2.0)], output)
    content = output.read_text(encoding="utf-8")
    assert "1\n00:00:01,000 --> 00:00:02,500" in content
    assert "3\n00:00:02,500 --> 00:00:03,500" in content


def test_text_to_srt_distributes_duration(tmp_path: Path) -> None:
    output = tmp_path / "text.srt"
    text = "Primera frase. Segunda frase. Tercera frase."
    text_to_srt(text, 9.0, output)
    content = output.read_text(encoding="utf-8")
    assert "1\n00:00:00,000" in content
    assert "00:00:09,000" in content
    assert content.count("-->") == 3


def test_split_caption_text_wraps_long_text() -> None:
    chunks = split_caption_text("palabra " * 60, max_chars=40)
    assert chunks
    assert all(len(chunk) <= 45 for chunk in chunks)
    assert split_caption_text("") == []


def test_build_timestamps_youtube_and_hours(tmp_path: Path) -> None:
    output = tmp_path / "timestamps.txt"
    build_timestamps(
        [("El comienzo", 2), ("La revelación", 3)],
        [0.0, 65.0, 3700.0],
        output,
    )
    content = output.read_text(encoding="utf-8").splitlines()
    assert content[0] == "00:00 Introducción"
    assert content[1] == "01:05 El comienzo"
    assert content[2] == "1:01:40 La revelación"
    assert seconds_to_youtube_timestamp(59) == "00:59"
    assert seconds_to_youtube_timestamp(3600) == "1:00:00"


def test_build_timestamps_empty_uses_intro(tmp_path: Path) -> None:
    output = tmp_path / "timestamps.txt"
    build_timestamps([], [], output)
    assert output.read_text(encoding="utf-8").strip() == "00:00 Introducción"


def test_build_timestamps_does_not_duplicate_zero_when_chapter_starts_first(
    tmp_path: Path,
) -> None:
    output = tmp_path / "timestamps.txt"
    build_timestamps(
        [("El silencio de la promesa", 1), ("La promesa llega hoy", 4)],
        [0.0, 167.0, 336.0, 515.0],
        output,
    )
    content = output.read_text(encoding="utf-8").splitlines()
    assert content == [
        "00:00 El silencio de la promesa",
        "08:35 La promesa llega hoy",
    ]
