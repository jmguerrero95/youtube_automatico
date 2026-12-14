"""Pruebas del procesamiento de imágenes."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.pipeline.image_processor import (
    clean_white_background,
    create_parchment,
    fit_on_canvas,
    make_contact_sheet,
    process_scene_image,
    render_closing_card,
    render_quote_card,
    save_parchment,
)


def _sample_image() -> Image.Image:
    image = Image.new("RGB", (100, 50), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 10, 79, 39), fill=(15, 15, 15))
    return image


def test_clean_white_background_and_ink_preserved() -> None:
    image = Image.new("RGB", (10, 10), (240, 240, 240))
    image.putpixel((0, 0), (20, 20, 20))
    image.putpixel((1, 1), (235, 235, 235))
    cleaned = clean_white_background(image)
    array = np.asarray(cleaned)
    assert tuple(array[5, 5]) == (255, 255, 255)
    assert tuple(array[0, 0]) == (16, 16, 16)
    assert tuple(array[1, 1]) == (235, 235, 235)


def test_process_scene_image_dimensions_and_no_distortion(tmp_path: Path) -> None:
    raw = tmp_path / "raw.png"
    _sample_image().save(raw)
    out_16 = tmp_path / "scene_clean_16x9.png"
    out_9 = tmp_path / "scene_clean_9x16.png"
    result_16, result_9 = process_scene_image(_sample_image(), out_16, out_9)
    assert result_16 == out_16
    assert result_9 == out_9
    image_16 = Image.open(out_16)
    image_9 = Image.open(out_9)
    assert image_16.size == (1920, 1080)
    assert image_9.size == (1080, 1920)
    array = np.asarray(image_16.convert("RGB"))
    dark_rows, dark_cols = np.where(array.mean(axis=2) < 100)
    assert dark_rows.size > 0
    width = dark_cols.max() - dark_cols.min() + 1
    height = dark_rows.max() - dark_rows.min() + 1
    assert 1.9 <= width / height <= 2.1
    assert tuple(array[0, 0]) == (255, 255, 255)


def test_fit_on_canvas_preserves_aspect() -> None:
    source = Image.new("RGB", (200, 100), (0, 0, 0))
    canvas = fit_on_canvas(source, (1000, 1000), margin_ratio=0)
    assert canvas.size == (1000, 1000)
    # La imagen 2:1 se centra sin estirarse.
    array = np.asarray(canvas)
    dark_rows, dark_cols = np.where(array.mean(axis=2) < 10)
    width = dark_cols.max() - dark_cols.min() + 1
    height = dark_rows.max() - dark_rows.min() + 1
    assert width == 200
    assert height == 100


def test_contact_sheet_generates_numbered_jpeg(tmp_path: Path) -> None:
    first = tmp_path / "one.png"
    second = tmp_path / "two.png"
    _sample_image().save(first)
    _sample_image().resize((200, 100)).save(second)
    output = tmp_path / "contact_sheet.jpg"
    make_contact_sheet([(1, first), (2, second)], output, columns=2)
    assert output.exists()
    assert output.stat().st_size > 1000
    image = Image.open(output)
    assert image.format == "JPEG"
    assert image.width >= 900


def test_parchment_is_warm_and_procedural(tmp_path: Path) -> None:
    parchment = create_parchment(320, 180, seed=3)
    array = np.asarray(parchment).astype(float)
    assert parchment.size == (320, 180)
    means = array.reshape(-1, 3).mean(axis=0)
    assert means[0] > means[1] > means[2]
    assert 200 < means[0] < 255
    output = tmp_path / "parchment.png"
    save_parchment(output, width=320, height=180)
    assert output.exists() and output.stat().st_size > 0


def test_quote_and_closing_cards(tmp_path: Path) -> None:
    quote = tmp_path / "quote.png"
    render_quote_card(
        "Bienaventurados los que trabajan por la paz",
        "Mateo 5:9",
        quote,
    )
    assert quote.exists()
    image = Image.open(quote)
    assert image.size == (1920, 1080)
    array = np.asarray(image.convert("RGB"))
    assert np.count_nonzero(array.mean(axis=2) < 80) > 100
    assert tuple(array[0, 0]) == (255, 255, 255)

    closing = tmp_path / "closing.png"
    render_closing_card("Historia completa aquí abajo", closing)
    assert closing.exists()
    assert Image.open(closing).size == (1080, 1920)


def test_closing_card_brand_is_optional(tmp_path: Path) -> None:
    default = tmp_path / "closing_default.png"
    render_closing_card("Historia completa aquí abajo", default)
    array = np.asarray(Image.open(default).convert("RGB"))
    # Sin brand_text no debe quedar ningún texto de marca en la franja inferior.
    assert np.count_nonzero(array[1700:, :, :].mean(axis=2) < 250) == 0

    branded = tmp_path / "closing_branded.png"
    render_closing_card(
        "Historia completa aquí abajo",
        branded,
        brand_text="Comunidad de Luz",
    )
    branded_array = np.asarray(Image.open(branded).convert("RGB"))
    assert np.count_nonzero(branded_array[1700:, :, :].mean(axis=2) < 250) > 0


def test_invalid_image_bytes_raise(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        process_scene_image(b"not-an-image", tmp_path / "x.png")
