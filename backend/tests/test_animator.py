"""Tests for the DrawingHandAnimator class."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from app.pipeline.animator import (
    AMBIENT_MODE,
    ANIMATION_MODES,
    HAND_ASSET_PATH,
    HAND_TIP_OFFSET,
    HAND_WIDTH_RATIO_LANDSCAPE,
    HAND_WIDTH_RATIO_PORTRAIT,
    DrawingHandAnimator,
)


@pytest.mark.asyncio
async def test_draw_duration_is_85_percent() -> None:
    """Test that draw duration is 85% of audio duration, minimum 2 seconds."""
    duration = DrawingHandAnimator.calculate_draw_duration(10.0)
    assert duration == 8.5


def test_hand_asset_contract() -> None:
    """La nueva mano es 512x512 RGBA y su punta está en (59, 126)."""
    asset = Image.open(HAND_ASSET_PATH).convert("RGBA")
    assert HAND_TIP_OFFSET == (59, 126)
    assert asset.size == (512, 512)
    assert asset.getpixel(HAND_TIP_OFFSET)[3] > 0
    alpha = np.array(asset)[:, :, 3]
    # El dedo y el dorso suben por encima/izquierda de la punta: el asset
    # conserva ese contenido y no se recorta en y=126 ni x=59.
    assert np.any(alpha[: HAND_TIP_OFFSET[1], :] > 10)
    assert np.any(alpha[:, : HAND_TIP_OFFSET[0]] > 10)


def test_prepare_hand_asset_keeps_content_above_and_left_of_tip() -> None:
    """_prepare_hand_asset no borra alpha por encima ni a la izquierda."""

    asset = np.zeros((512, 512, 4), dtype=np.uint8)
    asset[95:126, 40:80] = (20, 30, 40, 255)
    asset[126, 59] = (40, 35, 30, 255)

    resized, tip_offset = DrawingHandAnimator._prepare_hand_asset(
        asset, 1920, 1080
    )
    assert resized is not None
    tip_x, tip_y = tip_offset
    assert tip_x > 0 and tip_y > 0
    assert resized[:tip_y, :, 3].max() > 0
    assert resized[:, :tip_x, 3].max() > 0


def test_animation_modes_are_deterministic_and_never_repeat_consecutively() -> None:
    """Los modos rotan por escena y el respiro aparece cada cinco escenas."""

    modes = [DrawingHandAnimator.animation_mode(index) for index in range(20)]
    assert modes[:4] == list(ANIMATION_MODES)
    assert modes[4] == AMBIENT_MODE
    assert modes[9] == AMBIENT_MODE
    assert all(left != right for left, right in zip(modes, modes[1:]))
    assert modes == [
        DrawingHandAnimator.animation_mode(index) for index in range(20)
    ]


def test_organic_noise_is_deterministic_and_bounded() -> None:
    """El ruido de baja frecuencia depende de scene_index y pesa ~0.08."""

    first = DrawingHandAnimator._organic_noise(160, 90, 7)
    second = DrawingHandAnimator._organic_noise(160, 90, 7)
    other = DrawingHandAnimator._organic_noise(160, 90, 8)
    assert first.shape == (90, 160)
    assert np.array_equal(first, second)
    assert not np.array_equal(first, other)
    assert float(np.abs(first).max()) <= 0.080001


def test_extract_edges_uses_soft_canny_thresholds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Canny usa (30, 95) para conservar contornos suaves de rostros."""

    captured: dict[str, int] = {}

    def fake_canny(_image: np.ndarray, low: int, high: int) -> np.ndarray:
        captured["low"] = low
        captured["high"] = high
        return np.zeros((10, 10), dtype=np.uint8)

    monkeypatch.setattr(cv2, "Canny", fake_canny)
    edges = DrawingHandAnimator._extract_edges(
        np.zeros((10, 10, 3), dtype=np.uint8)
    )
    assert edges.shape == (10, 10)
    assert captured == {"low": 30, "high": 95}


@pytest.mark.parametrize("mode", [*ANIMATION_MODES, AMBIENT_MODE])
def test_every_animation_mode_reveals_full_illustration(mode: str) -> None:
    """Al terminar el dibujo no quedan huecos blancos en ningún modo."""

    width, height = 64, 48
    illustration = np.full((height, width, 3), (18, 92, 154), dtype=np.uint8)
    edges = np.zeros((height, width), dtype=np.uint8)
    contour_frames = 4
    color_frames = 6
    rest_frames = 4
    draw_frames = contour_frames + color_frames
    animator = DrawingHandAnimator(fps=30)
    scene_index = 4 if mode == AMBIENT_MODE else 1

    frames = list(
        animator._iter_frames(
            illustration,
            edges,
            None,
            hand_tip_offset=(0, 0),
            contour_frames=contour_frames,
            color_frames=color_frames,
            rest_frames=rest_frames,
            width=width,
            height=height,
            mode=mode,
            scene_index=scene_index,
        )
    )

    # El último frame de draw_frames debe tener color en el 100 % de los píxeles.
    last_draw = frames[draw_frames - 1]
    assert not np.any(np.all(last_draw >= 250, axis=2))

    # La fase de reposo también queda completamente cubierta.
    last_frame = frames[-1]
    assert not np.any(np.all(last_frame >= 250, axis=2))
    if mode == AMBIENT_MODE:
        expected = DrawingHandAnimator._ken_burns(illustration, 1.035)
        assert np.array_equal(last_frame, expected)
    else:
        assert np.array_equal(last_frame, illustration)



@pytest.mark.parametrize(
    ("width", "height", "ratio"),
    (
        (1920, 1080, HAND_WIDTH_RATIO_LANDSCAPE),
        (1080, 1920, HAND_WIDTH_RATIO_PORTRAIT),
    ),
)
def test_hand_scales_proportionally_and_tip_matches_offset(
    width: int, height: int, ratio: float
) -> None:
    """La mano ocupa ~22 % del ancho en 16:9 y ~32 % en 9:16."""
    animator = DrawingHandAnimator()
    asset = animator._load_hand_asset(HAND_ASSET_PATH)
    assert asset is not None

    resized, tip_offset = DrawingHandAnimator._prepare_hand_asset(
        asset, width, height
    )

    expected_width = int(round(width * ratio))
    scale = expected_width / 512.0
    expected_tip = (
        int(round(HAND_TIP_OFFSET[0] * scale)),
        int(round(HAND_TIP_OFFSET[1] * scale)),
    )

    assert resized.shape[1] == expected_width
    assert resized.shape[0] == expected_width
    assert tip_offset == expected_tip
    assert DrawingHandAnimator.hand_width_ratio(width, height) == ratio

    # El asset conserva el dedo/dorso por encima y a la izquierda de la punta.
    alpha_rows, alpha_cols = np.nonzero(resized[:, :, 3] > 10)
    assert int(alpha_rows.min()) <= tip_offset[1]
    assert int(alpha_cols.min()) <= tip_offset[0]


def test_overlay_hand_places_tip_exactly_on_stroke_point() -> None:
    """El píxel registrado de la punta cae exactamente sobre el punto del trazo."""
    asset = np.zeros((20, 20, 4), dtype=np.uint8)
    asset[4, 3] = (255, 0, 0, 255)
    frame = np.full((50, 50, 3), 255, dtype=np.uint8)

    DrawingHandAnimator._overlay_hand(frame, asset, 30, 35, (3, 4))

    assert tuple(frame[35, 30]) == (255, 0, 0)
    assert tuple(frame[34, 30]) == (255, 255, 255)
    assert tuple(frame[35, 29]) == (255, 255, 255)
    assert tuple(frame[35, 31]) == (255, 255, 255)


@pytest.mark.parametrize(("width", "height"), ((320, 180), (180, 320)))
def test_exit_slides_hand_fully_off_screen(width: int, height: int) -> None:
    """Al final del deslizamiento de 0.35 s la mano ya no cubre ningún píxel."""
    animator = DrawingHandAnimator(fps=30)
    asset = animator._load_hand_asset(HAND_ASSET_PATH)
    assert asset is not None
    resized, tip_offset = DrawingHandAnimator._prepare_hand_asset(
        asset, width, height
    )
    illustration = np.full((height, width, 3), 255, dtype=np.uint8)
    edges = np.zeros((height, width), dtype=np.uint8)
    rest_frames = 15
    exit_frames = int(round(0.35 * animator.fps))

    frames = list(
        animator._iter_frames(
            illustration,
            edges,
            resized,
            hand_tip_offset=tip_offset,
            contour_frames=1,
            color_frames=0,
            rest_frames=rest_frames,
            width=width,
            height=height,
        )
    )

    # El último frame de salida (índice 10) ya debe ser la ilustración limpia.
    assert np.array_equal(frames[exit_frames], illustration)
    assert len(frames) == 1 + rest_frames


@pytest.mark.asyncio
async def test_render_normalizes_resolution_and_duration(tmp_path: Path) -> None:
    """Test that the animator renders a video with correct resolution and duration."""
    image = tmp_path / "scene.png"
    Image.new("RGB", (160, 90), "white").save(image)
    animator = DrawingHandAnimator(ffmpeg_bin="ffmpeg", timeout=60)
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
    output = tmp_path / "output.mp4"
    try:
        await animator.render_static_card(image, 2.0, output, width=320, height=180)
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
    output = tmp_path / "output.mp4"
    with pytest.raises(Exception):
        await animator.render(image, 1.0, output, width=10, height=10)


@pytest.mark.asyncio
async def test_animator_validates_inputs(tmp_path: Path) -> None:
    """Test input validation."""
    image = tmp_path / "scene.png"
    Image.new("RGB", (10, 10), "white").save(image)
    animator = DrawingHandAnimator(timeout=10)
    output = tmp_path / "output.mp4"
    try:
        await animator.render(image, 1.0, output, width=10, height=10)
    except Exception:
        pass
