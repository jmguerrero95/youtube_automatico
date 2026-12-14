"""Procesamiento de imágenes, limpieza de fondo y tarjetas tipográficas."""

from __future__ import annotations

import io
import math
import textwrap
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

WHITE = (255, 255, 255)
PARCHMENT = (243, 234, 216)
INK = (27, 24, 20)

FONT_CANDIDATES = {
    "serif": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    ],
    "serif_bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    ],
    "sans": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ],
    "sans_bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ],
}


def load_font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Carga una fuente del sistema con respaldo seguro.

    Args:
        kind: ``serif``, ``serif_bold``, ``sans`` o ``sans_bold``.
        size: Tamaño en píxeles.

    Returns:
        Objeto de fuente listo para dibujar.
    """

    for candidate in FONT_CANDIDATES.get(kind, FONT_CANDIDATES["sans"]):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - Pillow antiguo
        return ImageFont.load_default()


def clean_white_background(image: Image.Image, threshold: int = 235) -> Image.Image:
    """Fuerza los blancos y refuerza las líneas de tinta.

    El umbral se aplica por canal: ``R > 235 and G > 235 and B > 235``.
    Después, los píxeles con luminancia menor a 80 se oscurecen ligeramente.

    Args:
        image: Imagen original.
        threshold: Nivel de blanco (por defecto 235).

    Returns:
        Nueva imagen RGB limpia.
    """

    rgb = image.convert("RGB")
    array = np.asarray(rgb).astype(np.uint8).copy()
    white_mask = (
        (array[:, :, 0] > threshold)
        & (array[:, :, 1] > threshold)
        & (array[:, :, 2] > threshold)
    )
    array[white_mask] = 255
    luminance = (
        0.299 * array[:, :, 0] + 0.587 * array[:, :, 1] + 0.114 * array[:, :, 2]
    )
    ink_mask = luminance < 80
    if ink_mask.any():
        array[ink_mask] = np.clip(
            array[ink_mask].astype(np.int16) * 0.82, 0, 255
        ).astype(np.uint8)
    return Image.fromarray(array, mode="RGB")


def fit_on_canvas(
    image: Image.Image,
    size: tuple[int, int],
    *,
    margin_ratio: float = 0.05,
    background: tuple[int, int, int] = WHITE,
) -> Image.Image:
    """Centra una imagen en un lienzo sin deformarla.

    Args:
        image: Imagen de entrada.
        size: ``(ancho, alto)`` del lienzo.
        margin_ratio: Margen proporcional en cada lado.
        background: Color de fondo.

    Returns:
        Imagen RGB del tamaño exacto solicitado.
    """

    width, height = size
    margin_x = int(width * margin_ratio)
    margin_y = int(height * margin_ratio)
    max_width = max(1, width - margin_x * 2)
    max_height = max(1, height - margin_y * 2)
    source = image.convert("RGB")
    source.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", size, background)
    x = (width - source.width) // 2
    y = (height - source.height) // 2
    canvas.paste(source, (x, y))
    return canvas


def process_scene_image(
    raw_image: bytes | Image.Image,
    output_16x9: Path,
    output_9x16: Path | None = None,
    *,
    width: int = 1920,
    height: int = 1080,
) -> tuple[Path, Path | None]:
    """Limpia una ilustración y genera los encuadres 16:9 y 9:16.

    Args:
        raw_image: Bytes de imagen o ``PIL.Image``.
        output_16x9: Ruta del PNG 1920x1080.
        output_9x16: Ruta opcional del PNG 1080x1920.
        width: Ancho del encuadre horizontal.
        height: Alto del encuadre horizontal.

    Returns:
        Rutas generadas.

    Raises:
        ValueError: Si los bytes no contienen una imagen válida.
    """

    if isinstance(raw_image, bytes):
        try:
            image = Image.open(io.BytesIO(raw_image))
            image.load()
        except Exception as exc:
            raise ValueError(f"Imagen generada inválida: {exc}") from exc
    else:
        image = raw_image

    # Recorte full-bleed limpio: cubre el encuadre sin deformar ni añadir
    # bordes blancos, preservando los colores claros de la ilustración.
    source = image.convert("RGB")
    output_16x9.parent.mkdir(parents=True, exist_ok=True)
    canvas_16x9 = ImageOps.fit(
        source,
        (width, height),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.35),
    )
    canvas_16x9.save(output_16x9, format="PNG", optimize=True)
    vertical: Path | None = None
    if output_9x16 is not None:
        canvas_9x16 = ImageOps.fit(
            source,
            (1080, 1920),
            method=Image.Resampling.LANCZOS,
        )
        output_9x16.parent.mkdir(parents=True, exist_ok=True)
        canvas_9x16.save(output_9x16, format="PNG", optimize=True)
        vertical = output_9x16
    return output_16x9, vertical


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    lines: Sequence[str],
    font: ImageFont.ImageFont,
    width: int,
    start_y: int,
    *,
    fill: tuple[int, int, int] = INK,
    spacing: int = 22,
) -> int:
    """Dibuja líneas centradas y devuelve la coordenada Y final."""

    y = start_y
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        line_width = bbox[2] - bbox[0]
        draw.text(((width - line_width) // 2, y), line, font=font, fill=fill)
        y += (bbox[3] - bbox[1]) + spacing
    return y


def _wrap_with_font(
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
    *,
    max_lines: int = 12,
) -> list[str]:
    """Ajusta texto a un ancho usando medición real de la fuente."""

    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if not current:
            current = candidate
            continue
        bbox = font.getbbox(candidate)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
            if len(lines) >= max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines or textwrap.wrap(text, width=40)[:max_lines]


def render_quote_card(
    quote_text: str,
    reference: str | None,
    output_path: Path,
    *,
    size: tuple[int, int] = (1920, 1080),
    brand_text: str | None = None,
) -> Path:
    """Renderiza una placa tipográfica sobre fondo blanco puro.

    Args:
        quote_text: Texto de la cita.
        reference: Referencia bíblica o autor.
        output_path: PNG de salida.
        size: Tamaño del lienzo.
        brand_text: Marca opcional; si es ``None`` no se dibuja ningún texto fijo.

    Returns:
        Ruta escrita.
    """

    width, height = size
    image = Image.new("RGB", size, WHITE)
    draw = ImageDraw.Draw(image)

    def build_for(scale: float) -> tuple[list[str], list[str], Any, Any, Any]:
        quote_font = load_font("serif", max(28, int(74 * scale)))
        ref_font = load_font("serif", max(20, int(40 * scale)))
        small_font = load_font("sans", max(16, int(26 * scale)))
        max_text_width = int(width * 0.76)
        lines = _wrap_with_font(f'“{quote_text}”', quote_font, max_text_width)
        ref_lines = (
            _wrap_with_font(f"— {reference}", ref_font, max_text_width)
            if reference
            else []
        )
        return lines, ref_lines, quote_font, ref_font, small_font

    scale = min(width / 1920, height / 1080)
    lines, ref_lines, quote_font, ref_font, small_font = build_for(scale)
    line_height = int(92 * scale)
    total_height = len(lines) * line_height + (
        len(ref_lines) * int(56 * scale) + int(30 * scale) if ref_lines else 0
    )
    y = max(int(height * 0.18), (height - total_height) // 2 - int(30 * scale))
    y = _draw_centered_text(
        draw,
        lines,
        quote_font,
        width,
        y,
        spacing=int(26 * scale),
    )
    # Línea decorativa
    line_y = y + int(14 * scale)
    draw.line(
        (
            int(width * 0.36),
            line_y,
            int(width * 0.64),
            line_y,
        ),
        fill=(140, 114, 72),
        width=max(1, int(2 * scale)),
    )
    y = line_y + int(28 * scale)
    if ref_lines:
        _draw_centered_text(
            draw,
            ref_lines,
            ref_font,
            width,
            y,
            fill=(94, 76, 52),
            spacing=int(14 * scale),
        )
    if brand_text:
        brand_font = load_font("sans", max(14, int(20 * scale)))
        draw.text(
            (int(width * 0.05), int(height * 0.95)),
            brand_text,
            font=brand_font,
            fill=(165, 148, 122),
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="PNG", optimize=True)
    return output_path


def render_closing_card(
    text: str,
    output_path: Path,
    *,
    size: tuple[int, int] = (1080, 1920),
    brand_text: str | None = None,
) -> Path:
    """Crea la tarjeta final de un Short.

    Args:
        text: Mensaje configurable.
        output_path: PNG de salida.
        size: Resolución vertical.
        brand_text: Marca opcional; si es ``None`` o está vacía no se dibuja.

    Returns:
        Ruta escrita.
    """

    width, height = size
    image = Image.new("RGB", size, WHITE)
    draw = ImageDraw.Draw(image)
    scale = min(width / 1080, height / 1920)
    font = load_font("serif_bold", max(24, int(66 * scale)))
    arrow_font = load_font("sans_bold", max(30, int(110 * scale)))
    lines = _wrap_with_font(text, font, int(width * 0.82), max_lines=8)
    total = len(lines) * int(92 * scale)
    y = (height - total) // 2 - int(80 * scale)
    y = _draw_centered_text(
        draw, lines, font, width, y, spacing=int(30 * scale)
    )
    arrow = "↓"
    if arrow not in text and "⬇" not in text:
        bbox = draw.textbbox((0, 0), arrow, font=arrow_font)
        draw.text(
            ((width - (bbox[2] - bbox[0])) // 2, y + int(40 * scale)),
            arrow,
            font=arrow_font,
            fill=(150, 112, 50),
        )
    if brand_text:
        brand_font = load_font("sans", max(14, int(24 * scale)))
        bbox = draw.textbbox((0, 0), brand_text, font=brand_font)
        draw.text(
            ((width - (bbox[2] - bbox[0])) // 2, int(height * 0.93)),
            brand_text,
            font=brand_font,
            fill=(160, 145, 120),
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="PNG", optimize=True)
    return output_path


def create_parchment(
    width: int = 1920,
    height: int = 1080,
    *,
    seed: int = 7,
) -> Image.Image:
    """Genera una textura de pergamino cálida procedural.

    Args:
        width: Ancho de la textura.
        height: Alto de la textura.
        seed: Semilla determinista.

    Returns:
        Imagen RGB de pergamino.
    """

    rng = np.random.default_rng(seed)
    base = np.array(PARCHMENT, dtype=np.float32)
    noise = rng.normal(0, 5.5, size=(height, width, 1)).astype(np.float32)
    # Ruido de baja frecuencia para manchas orgánicas.
    low = rng.normal(0, 1, size=(max(2, height // 12), max(2, width // 12)))
    low_image = Image.fromarray(
        np.clip(low * 24 + 128, 0, 255).astype(np.uint8), mode="L"
    ).resize((width, height), Image.Resampling.BICUBIC)
    low_array = (np.asarray(low_image).astype(np.float32) - 128).reshape(
        height, width, 1
    )
    array = base + noise + low_array * 0.35

    fibers = np.ones((height, width, 1), dtype=np.float32)
    for _ in range(max(18, width // 80)):
        x = int(rng.integers(0, width))
        length = int(rng.integers(height // 20, max(height // 20 + 1, height // 2)))
        y0 = int(rng.integers(0, max(1, height - length)))
        fibers[y0 : y0 + length, max(0, x - 1) : x + 1, 0] *= 0.965
    for _ in range(max(10, height // 90)):
        y = int(rng.integers(0, height))
        length = int(rng.integers(width // 30, max(width // 30 + 1, width // 2)))
        x0 = int(rng.integers(0, max(1, width - length)))
        fibers[max(0, y - 1) : y + 1, x0 : x0 + length, 0] *= 0.975
    array *= fibers

    # Viñeta muy suave en los bordes.
    yy, xx = np.mgrid[0:height, 0:width]
    cx, cy = width / 2, height / 2
    radius = math.sqrt(cx * cx + cy * cy)
    distance = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / radius
    vignette = np.clip(1.0 - 0.055 * distance**2, 0.9, 1.0).reshape(height, width, 1)
    array *= vignette

    output = Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), mode="RGB")
    output = output.filter(ImageFilter.GaussianBlur(radius=0.35))
    # Manchas de envejecimiento sutiles y deterministas.
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for _ in range(7):
        x = int(rng.integers(0, width))
        y = int(rng.integers(0, height))
        rx = int(rng.integers(width // 30, max(width // 30 + 1, width // 8)))
        ry = int(rng.integers(height // 30, max(height // 30 + 1, height // 8)))
        alpha = int(rng.integers(4, 12))
        draw.ellipse((x - rx, y - ry, x + rx, y + ry), fill=(120, 86, 40, alpha))
    output = Image.alpha_composite(output.convert("RGBA"), overlay).convert("RGB")
    return output


def save_parchment(path: Path, *, width: int = 1920, height: int = 1080) -> Path:
    """Genera y guarda el pergamino integrado."""

    path.parent.mkdir(parents=True, exist_ok=True)
    create_parchment(width, height).save(path, format="PNG", optimize=True)
    return path


def _placeholder_thumb(width: int, height: int, label: str) -> Image.Image:
    """Miniatura de respaldo para escenas sin imagen."""

    image = Image.new("RGB", (width, height), (236, 226, 208))
    draw = ImageDraw.Draw(image)
    font = load_font("serif", max(18, height // 8))
    bbox = draw.textbbox((0, 0), label, font=font)
    draw.text(
        ((width - (bbox[2] - bbox[0])) // 2, (height - (bbox[3] - bbox[1])) // 2),
        label,
        font=font,
        fill=(120, 100, 74),
    )
    return image


def make_contact_sheet(
    entries: Iterable[tuple[int, Path]],
    output_path: Path,
    *,
    columns: int = 4,
    thumb_size: tuple[int, int] = (480, 270),
) -> Path:
    """Construye la hoja de contacto numerada de todas las escenas.

    Args:
        entries: Pares ``(número, ruta_imagen)``.
        output_path: JPG de salida.
        columns: Columnas de la cuadrícula.
        thumb_size: Tamaño de cada miniatura.

    Returns:
        Ruta escrita.
    """

    items = list(entries)
    columns = max(1, columns)
    rows = max(1, math.ceil(len(items) / columns))
    thumb_w, thumb_h = thumb_size
    margin = 28
    label_height = 36
    header_height = 82
    cell_w = thumb_w + margin
    cell_h = thumb_h + label_height + margin
    width = columns * cell_w + margin
    height = header_height + rows * cell_h + margin
    sheet = Image.new("RGB", (width, height), (243, 234, 216))
    draw = ImageDraw.Draw(sheet)
    title_font = load_font("serif_bold", 34)
    label_font = load_font("sans_bold", 24)
    draw.text(
        (margin, 22),
        "CATÓLICO VIDEO STUDIO — HOJA DE CONTACTO",
        font=title_font,
        fill=(48, 38, 26),
    )
    for position, (number, path) in enumerate(items):
        row, column = divmod(position, columns)
        x = margin + column * cell_w
        y = header_height + row * cell_h
        try:
            if path.exists() and path.stat().st_size > 0:
                image = Image.open(path).convert("RGB")
                image.thumbnail((thumb_w, thumb_h), Image.Resampling.LANCZOS)
            else:
                image = _placeholder_thumb(thumb_w, thumb_h, "SIN IMAGEN")
        except Exception:
            image = _placeholder_thumb(thumb_w, thumb_h, "ERROR")
        canvas = Image.new("RGB", (thumb_w, thumb_h), (255, 255, 255))
        canvas.paste(
            image,
            ((thumb_w - image.width) // 2, (thumb_h - image.height) // 2),
        )
        sheet.paste(canvas, (x, y))
        draw.rectangle(
            (x, y, x + thumb_w - 1, y + thumb_h - 1),
            outline=(178, 158, 128),
            width=1,
        )
        draw.text(
            (x + 4, y + thumb_h + 4),
            f"{number:02d}",
            font=label_font,
            fill=(74, 58, 38),
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output_path, format="JPEG", quality=88, optimize=True)
    return output_path
