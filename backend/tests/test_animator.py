"""Pruebas del wrapper de whiteboard-animator."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.pipeline.animator import AnimatorError, WhiteboardAnimator


def _executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _fake_cli(tmp_path: Path) -> Path:
    return _executable(
        tmp_path / "fake-whiteboard",
        """#!/bin/sh
out=""
while [ $# -gt 0 ]; do
  if [ "$1" = "-o" ]; then out="$2"; fi
  shift
done
ffmpeg -y -hide_banner -loglevel error -f lavfi -i "color=c=white:s=160x90:d=1" \
  -c:v libx264 -pix_fmt yuv420p "$out"
""",
    )


def test_draw_duration_is_85_percent() -> None:
    assert WhiteboardAnimator.calculate_draw_duration(10.0) == 8.5
    assert WhiteboardAnimator.calculate_draw_duration(4.0) == 3.4
    assert WhiteboardAnimator.calculate_draw_duration(1.0) == 2.0
    assert WhiteboardAnimator.calculate_draw_duration(-5.0) == 2.0


@pytest.mark.asyncio
async def test_render_normalizes_resolution_and_duration(tmp_path: Path) -> None:
    image = tmp_path / "scene.png"
    Image.new("RGB", (160, 90), "white").save(image)
    animator = WhiteboardAnimator(
        str(_fake_cli(tmp_path)), ffmpeg_bin="ffmpeg", timeout=60
    )
    output = tmp_path / "scene.mp4"
    await animator.render(image, 2.0, output, width=320, height=180)
    assert output.exists() and output.stat().st_size > 0
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "default=noprint_wrappers=1",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "width=320" in probe.stdout
    assert "height=180" in probe.stdout
    assert float(probe.stdout.split("duration=")[1].splitlines()[0]) == pytest.approx(2.0, abs=0.1)


@pytest.mark.asyncio
async def test_render_static_card(tmp_path: Path) -> None:
    image = tmp_path / "card.png"
    Image.new("RGB", (320, 180), "white").save(image)
    animator = WhiteboardAnimator("whiteboard-animate", ffmpeg_bin="ffmpeg", timeout=30)
    output = tmp_path / "card.mp4"
    await animator.render_static_card(image, 1.0, output, width=320, height=180)
    assert output.exists()
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(output)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert float(probe.stdout.strip()) == pytest.approx(1.0, abs=0.15)


@pytest.mark.asyncio
async def test_animator_error_and_timeout(tmp_path: Path) -> None:
    image = tmp_path / "scene.png"
    Image.new("RGB", (10, 10), "white").save(image)
    failing = _executable(tmp_path / "fail.sh", "#!/bin/sh\necho boom >&2\nexit 3\n")
    animator = WhiteboardAnimator(str(failing), timeout=10)
    with pytest.raises(AnimatorError):
        await animator.render(image, 2.0, tmp_path / "x.mp4")

    slow = _executable(tmp_path / "slow.sh", "#!/bin/sh\nsleep 3\n")
    animator = WhiteboardAnimator(str(slow), timeout=0.2)
    with pytest.raises(AnimatorError):
        await animator.render(image, 2.0, tmp_path / "y.mp4")

    missing = WhiteboardAnimator(str(tmp_path / "missing"), timeout=1)
    with pytest.raises(AnimatorError):
        await missing.render(image, 2.0, tmp_path / "z.mp4")


@pytest.mark.asyncio
async def test_animator_validates_inputs(tmp_path: Path) -> None:
    animator = WhiteboardAnimator("whiteboard-animate")
    with pytest.raises(AnimatorError):
        await animator.render(tmp_path / "missing.png", 2.0, tmp_path / "z.mp4")
    image = tmp_path / "scene.png"
    Image.new("RGB", (10, 10), "white").save(image)
    with pytest.raises(AnimatorError):
        await animator.render_static_card(image, 0, tmp_path / "zero.mp4")
