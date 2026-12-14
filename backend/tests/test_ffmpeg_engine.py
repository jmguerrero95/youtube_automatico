"""Pruebas de integración reales del motor FFmpeg."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.pipeline.ffmpeg_engine import FFmpegEngine
from app.pipeline.image_processor import create_parchment
from app.utils.media import probe_media


def _run(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
        check=True,
        timeout=120,
    )


def _make_video(path: Path, width: int, height: int, duration: float) -> Path:
    _run(
        "-f",
        "lavfi",
        "-i",
        f"color=c=white:s={width}x{height}:d={duration}:r=30",
        "-vf",
        "drawbox=x=100:y=80:w=180:h=140:color=black:t=fill",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "26",
        "-pix_fmt",
        "yuv420p",
        str(path),
    )
    return path


def _make_audio(path: Path, duration: float) -> Path:
    _run(
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration}",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        str(path),
    )
    return path


def _make_seal(path: Path) -> Path:
    image = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((10, 10, 110, 110), fill=(120, 80, 30, 255))
    image.save(path)
    return path


@pytest.fixture
def assets(tmp_path: Path) -> dict[str, Path]:
    parchment = tmp_path / "parchment.png"
    create_parchment(1920, 1080, seed=11).save(parchment)
    audio = _make_audio(tmp_path / "voice.mp3", 2.0)
    music = _make_audio(tmp_path / "music.mp3", 1.0)
    seal = _make_seal(tmp_path / "seal.png")
    video = _make_video(tmp_path / "animation.mp4", 1920, 1080, 2.0)
    short = _make_video(tmp_path / "animation_short.mp4", 1080, 1920, 2.0)
    srt = tmp_path / "voice.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:01,800\nLa luz vence a la oscuridad\n",
        encoding="utf-8",
    )
    return {
        "parchment": parchment,
        "audio": audio,
        "music": music,
        "seal": seal,
        "video": video,
        "short": short,
        "srt": srt,
    }


@pytest.mark.asyncio
async def test_build_clip_with_parchment_seal_fades_and_audio(
    tmp_path: Path, assets: dict[str, Path]
) -> None:
    engine = FFmpegEngine(fonts_dir="/usr/share/fonts")
    output = tmp_path / "clip.mp4"
    await engine.build_clip(
        assets["video"],
        assets["audio"],
        output,
        2.0,
        assets["parchment"],
        seal_path=assets["seal"],
        width=1920,
        height=1080,
        use_parchment=True,
    )
    data = await probe_media(output)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    assert video["width"] == 1920
    assert video["height"] == 1080
    assert video["pix_fmt"] == "yuv420p"
    assert any(s["codec_type"] == "audio" for s in data["streams"])
    assert float(data["format"]["duration"]) == pytest.approx(2.0, abs=0.2)

    frame = tmp_path / "frame.png"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            "1.0",
            "-i",
            str(output),
            "-frames:v",
            "1",
            str(frame),
        ],
        check=True,
        timeout=60,
    )
    array = np.asarray(Image.open(frame).convert("RGB")).astype(int)
    mean = array.reshape(-1, 3).mean(axis=0)
    assert mean[0] > mean[1] > mean[2]
    assert mean[0] < 250  # el blanco puro adoptó la textura


@pytest.mark.asyncio
async def test_build_clip_without_parchment_keeps_white_background(
    tmp_path: Path, assets: dict[str, Path]
) -> None:
    """Con ``use_parchment=False`` el pergamino no se aplica aunque exista."""
    engine = FFmpegEngine(fonts_dir="/usr/share/fonts")
    output = tmp_path / "clip_white.mp4"
    await engine.build_clip(
        assets["video"],
        assets["audio"],
        output,
        2.0,
        assets["parchment"],
        width=1920,
        height=1080,
        use_parchment=False,
    )
    data = await probe_media(output)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    assert video["width"] == 1920
    assert video["height"] == 1080

    frame = tmp_path / "frame_white.png"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            "1.0",
            "-i",
            str(output),
            "-frames:v",
            "1",
            str(frame),
        ],
        check=True,
        timeout=60,
    )
    array = np.asarray(Image.open(frame).convert("RGB")).astype(int)
    background = array[10, 10]
    assert np.all(background >= 250)
    assert np.array_equal(background, array[10, 1910])


@pytest.mark.asyncio
async def test_concat_and_music_mix(
    tmp_path: Path, assets: dict[str, Path]
) -> None:
    engine = FFmpegEngine()
    clips: list[Path] = []
    for index in range(2):
        output = tmp_path / f"clip_{index}.mp4"
        await engine.build_clip(
            assets["video"],
            assets["audio"],
            output,
            2.0,
            assets["parchment"],
            width=640,
            height=360,
        )
        clips.append(output)
    concatenated = tmp_path / "concat.mp4"
    await engine.concat(clips, concatenated)
    data = await probe_media(concatenated)
    assert float(data["format"]["duration"]) == pytest.approx(4.0, abs=0.3)

    final = tmp_path / "final.mp4"
    await engine.mix_music(concatenated, assets["music"], final, volume=0.09)
    data = await probe_media(final)
    assert float(data["format"]["duration"]) == pytest.approx(4.0, abs=0.3)
    assert any(s["codec_type"] == "audio" for s in data["streams"])
    assert any(s["codec_type"] == "video" for s in data["streams"])


@pytest.mark.asyncio
async def test_short_916_with_burned_subtitles(
    tmp_path: Path, assets: dict[str, Path]
) -> None:
    engine = FFmpegEngine()
    output = tmp_path / "short.mp4"
    await engine.build_clip(
        assets["short"],
        assets["audio"],
        output,
        2.0,
        assets["parchment"],
        seal_path=assets["seal"],
        width=1080,
        height=1920,
        subtitles_path=assets["srt"],
        burn_subtitles=True,
    )
    data = await probe_media(output)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    assert video["width"] == 1080
    assert video["height"] == 1920
    assert any(s["codec_type"] == "audio" for s in data["streams"])


@pytest.mark.asyncio
async def test_engine_errors(tmp_path: Path, assets: dict[str, Path]) -> None:
    engine = FFmpegEngine()
    with pytest.raises(Exception):
        await engine.build_clip(
            tmp_path / "missing.mp4",
            assets["audio"],
            tmp_path / "x.mp4",
            2.0,
            assets["parchment"],
        )
    with pytest.raises(Exception):
        await engine.concat([], tmp_path / "empty.mp4")
