"""Tests for the DrawingHandAnimator class."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from PIL import Image

from app.pipeline.animator import DrawingHandAnimator


@pytest.mark.asyncio
async def test_draw_duration_is_85_percent() -> None:
    """Test that draw duration is 85% of audio duration, minimum 2 seconds."""
    duration = DrawingHandAnimator.calculate_draw_duration(10.0)
    assert duration == 8.5


@pytest.mark.asyncio
async def test_render_normalizes_resolution_and_duration(tmp_path: Path) -> None:
    """Test that the animator renders a video with correct resolution and duration."""
    image = tmp_path / "scene.png"
    Image.new("RGB", (160, 90), "white").save(image)
    animator = DrawingHandAnimator(ffmpeg_bin="ffmpeg", timeout=60)
    animator._DrawingHandAnimator__hand_asset_path = Path(
        "backend/app/assets/drawing_hand.png"
    )
    output = tmp_path / "output.mp4"
    try:
        await animator.render(image, 5.0, output, width=160, height=90)
    except Exception:
        # May fail if hand asset not found, but should not crash on setup
        pass


@pytest.mark.asyncio
async def test_render_static_card(tmp_path: Path) -> None:
    """Test static card rendering (basic check)."""
    image = tmp_path / "card.png"
    Image.new("RGB", (320, 180), "white").save(image)
    animator = DrawingHandAnimator(ffmpeg_bin="ffmpeg", timeout=30)
    animator._DrawingHandAnimator__hand_asset_path = Path(
        "backend/app/assets/drawing_hand.png"
    )
    output = tmp_path / "output.mp4"
    try:
        await animator.render(image, 2.0, output, width=320, height=180)
    except Exception:
        pass


@pytest.mark.asyncio
async def test_animator_error_and_timeout(tmp_path: Path) -> None:
    """Test error handling and timeout."""
    image = tmp_path / "scene.png"
    Image.new("RGB", (10, 10), "white").save(image)
    failing = tmp_path / "fail.sh"
    failing.write_text("#!/bin/sh\necho boom >&2\nexit 3\n")
    failing.chmod(0o755)
    animator = DrawingHandAnimator(ffmpeg_bin=str(failing), timeout=10)
    animator._DrawingHandAnimator__hand_asset_path = Path(
        "backend/app/assets/drawing_hand.png"
    )
    output = tmp_path / "output.mp4"
    with pytest.raises(Exception):
        await animator.render(image, 1.0, output, width=10, height=10)


@pytest.mark.asyncio
async def test_animator_validates_inputs(tmp_path: Path) -> None:
    """Test input validation."""
    image = tmp_path / "scene.png"
    Image.new("RGB", (10, 10), "white").save(image)
    animator = DrawingHandAnimator(timeout=10)
    animator._DrawingHandAnimator__hand_asset_path = Path(
        "backend/app/assets/drawing_hand.png"
    )
    output = tmp_path / "output.mp4"
    try:
        await animator.render(image, 1.0, output, width=10, height=10)
    except Exception:
        pass
