"""Motor de animación propio: mano dibujando sobre lienzo blanco.

Implementa dos fases durante ``draw_duration`` (85 % del audio):

1. **Fase de contornos** (60 %): trazado acumulativo de los bordes reales de la
   ilustración con OpenCV. La tinta se dibuja permanentemente sobre un lienzo
   blanco y la mano sigue el último punto trazado.
2. **Fase de color** (40 %): revelado vectorizado del color original con un
   frente orgánico (zonas, radial, pinceladas horizontales o simultáneo) y ruido
   suave de baja frecuencia, sin bucles por fila en Python.

Cada cinco escenas se intercala un respiro ``ambient_wash``: revelado de color
sin mano y micro-zoom Ken Burns (1.00 → 1.035).

El último 15 % del audio muestra la escena completa: la mano se desliza fuera
de cámara por la esquina inferior derecha durante los primeros 0.35 s y el resto
de frames son la ilustración limpia.

El motor envía cada frame directamente por ``stdin`` a ``ffmpeg`` en rawvideo
para consumir poca RAM y evitar acumular fotogramas en memoria.

El asset ``drawing_hand.png`` vive en ``backend/app/assets/`` y representa una
mano ilustrada sosteniendo un estilógrafo. La punta de la pluma está registrada
en la constante :data:`HAND_TIP_OFFSET`, que permite alinearla exactamente sobre
el punto que se está dibujando.
"""

from __future__ import annotations

import asyncio
import logging
import math
from pathlib import Path
from typing import Iterator, Optional, Sequence, Tuple

import cv2
import numpy as np
from PIL import Image

from ..utils.media import run_command

logger = logging.getLogger(__name__)

HAND_ASSET_PATH = Path(__file__).resolve().parent.parent / "assets" / "drawing_hand.png"

# Coordenada exacta de la punta de la pluma dentro del sprite 512x512.
HAND_TIP_OFFSET = (59, 126)

# Proporción del sprite respecto al ancho del lienzo.
HAND_WIDTH_RATIO_LANDSCAPE = 0.22
HAND_WIDTH_RATIO_PORTRAIT = 0.32

# Tinta marrón oscura usada para el trazado de contornos.
INK_COLOR = (45, 35, 28)

# Modos de revelado orgánico. Se rotan de forma determinista con scene_index.
ANIMATION_MODES = ("zones", "radial", "horizontal_brush", "simultaneous")
AMBIENT_MODE = "ambient_wash"


class AnimatorError(RuntimeError):
    """Error controlado del motor de animación."""


class DrawingHandAnimator:
    """Genera un vídeo de mano dibujando la ilustración.

    La animación consta de dos fases durante ``draw_duration``:

    1. **Fase de contornos** (60 % del tiempo): se extraen los bordes de la
       ilustración con OpenCV y se dibujan progresivamente sobre un lienzo
       blanco. La punta del lápiz (asset ``drawing_hand.png``) sigue cada trazo.
    2. **Fase de color** (40 % del tiempo): se revela el color completo de la
       ilustración con un frente orgánico que depende de ``scene_index``
       (``zones``, ``radial``, ``horizontal_brush`` o ``simultaneous``).

    Después de ``draw_duration``, los últimos ``15 %`` del audio muestran la
    ilustración completa y la mano se desliza fuera de cámara por la esquina
    inferior derecha, quedando el fotograma limpio.

    El output es un MP4 rawvideo piped a ``ffmpeg``:

    * formato ``rgb24``, 1920×1080 o 1080×1920;
    * 30 fps;
    * codec ``libx264`` con ``-preset fast -crf 20``;
    * sin archivos intermedios de fotogramas (streaming desde ``stdin``).
    """

    def __init__(
        self,
        *,
        ffmpeg_bin: str = "ffmpeg",
        timeout: float = 900.0,
        fps: int = 30,
        crf: int = 20,
        hand_asset: Path = HAND_ASSET_PATH,
    ) -> None:
        """Configura el motor de animación con mano.

        Args:
            ffmpeg_bin: Ejecutable de FFmpeg.
            timeout: Timeout máximo por animación (segundos).
            fps: Frames por segundo del vídeo de salida.
            crf: Factor de tasa de codificación libx264 (menor = mejor calidad).
            hand_asset: Ruta a ``drawing_hand.png`` (mano con estilógrafo).
        """

        self.ffmpeg_bin = ffmpeg_bin
        self.timeout = timeout
        self.fps = fps
        self.crf = crf
        self.hand_asset = hand_asset

        if not hand_asset.exists():
            logger.warning(
                "Asset de mano %s no encontrado; la animación continuará sin mano",
                hand_asset,
            )

    @staticmethod
    def calculate_draw_duration(audio_duration: float) -> float:
        """Calcula el 85 % de dibujo, con mínimo de 2 segundos.

        Args:
            audio_duration: Duración del audio en segundos.

        Returns:
            Duración de dibujo redondeada a centésimas.
        """

        return max(2.0, round(max(0.0, audio_duration) * 0.85, 2))

    @staticmethod
    def _load_hand_asset(asset_path: Path) -> Optional[np.ndarray]:
        """Carga el asset de la mano como array numpy RGBA."""

        try:
            pil_img = Image.open(asset_path).convert("RGBA")
            return np.array(pil_img, dtype=np.uint8)
        except Exception as exc:  # pragma: no cover - asset ausente o corrupto
            logger.warning("No se pudo cargar el asset de mano: %s", exc)
            return None

    @staticmethod
    def hand_width_ratio(width: int, height: int) -> float:
        """Devuelve la proporción del sprite según la orientación del lienzo."""

        return (
            HAND_WIDTH_RATIO_PORTRAIT
            if height > width
            else HAND_WIDTH_RATIO_LANDSCAPE
        )

    @classmethod
    def _prepare_hand_asset(
        cls,
        hand_asset: Optional[np.ndarray],
        width: int,
        height: int,
    ) -> tuple[Optional[np.ndarray], tuple[int, int]]:
        """Escala el sprite y su punta para que la mano tenga tamaño natural.

        El sprite ocupa ~22 % del ancho en 16:9 y ~32 % en 9:16. La punta del
        lápiz se escala con el mismo factor para que siga coincidiendo con el
        trazo.
        """

        if hand_asset is None:
            return None, HAND_TIP_OFFSET

        asset_h, asset_w = hand_asset.shape[:2]
        if asset_w <= 0 or asset_h <= 0:  # pragma: no cover - asset inválido
            return None, HAND_TIP_OFFSET

        target_width = max(1, int(round(width * cls.hand_width_ratio(width, height))))
        scale = target_width / float(asset_w)
        target_height = max(1, int(round(asset_h * scale)))
        resized = np.array(
            Image.fromarray(hand_asset, mode="RGBA").resize(
                (target_width, target_height),
                Image.Resampling.LANCZOS,
            ),
            dtype=np.uint8,
            copy=True,
        )
        tip_x = int(round(HAND_TIP_OFFSET[0] * scale))
        tip_y = int(round(HAND_TIP_OFFSET[1] * scale))

        # La mano natural tiene dedos y dorso por encima/izquierda de la punta:
        # no recortamos alpha ni forzamos píxeles, solo registramos la punta.
        return resized, (tip_x, tip_y)

    @staticmethod
    def _extract_edges(image_rgb: np.ndarray) -> np.ndarray:
        """Extrae los bordes de una ilustración RGB con Canny.

        No se invierte la imagen de bordes: ``findContours`` espera las líneas
        blancas sobre fondo negro.
        """

        gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
        blurred = cv2.GaussianBlur(gray, (3, 3), 0)
        return cv2.Canny(blurred, 30, 95)

    @staticmethod
    def _order_contours(
        contours: Sequence[np.ndarray], height: int
    ) -> list[np.ndarray]:
        """Ordena contornos por bloques espaciales (izquierda→derecha, arriba→abajo)."""

        block_height = max(1, height // 8)

        def _key(contour: np.ndarray) -> tuple[int, int]:
            x, y, _, _ = cv2.boundingRect(contour)
            return (y // block_height, x)

        return sorted(contours, key=_key)

    @classmethod
    def _build_contour_chunks(
        cls,
        edges: np.ndarray,
        height: int,
        target_chunks: int,
    ) -> list[np.ndarray]:
        """Divide los contornos en segmentos que se trazarán frame a frame."""

        contours, _ = cv2.findContours(
            edges,
            cv2.RETR_LIST,
            cv2.CHAIN_APPROX_NONE,
        )
        filtered = [contour for contour in contours if len(contour) >= 8]
        if not filtered or target_chunks <= 0:
            return []

        ordered = cls._order_contours(filtered, height)
        total_points = sum(len(contour) for contour in ordered)
        chunk_size = max(2, int(math.ceil(total_points / max(1, target_chunks))))

        chunks: list[np.ndarray] = []
        for contour in ordered:
            points = contour.reshape(-1, 2)
            count = len(points)
            if count < 2:
                continue
            start = 0
            while start < count - 1:
                end = min(count, start + chunk_size + 1)
                segment = points[start:end]
                if len(segment) >= 2:
                    chunks.append(segment)
                if end >= count:
                    break
                start = end - 1
        return chunks

    @staticmethod
    def _overlay_hand(
        frame: np.ndarray,
        hand_asset: Optional[np.ndarray],
        tip_x: float,
        tip_y: float,
        tip_offset: tuple[int, int] = HAND_TIP_OFFSET,
    ) -> None:
        """Superpone la mano alineando su punta exactamente en ``(tip_x, tip_y)``."""

        if hand_asset is None:
            return

        frame_h, frame_w = frame.shape[:2]
        asset_h, asset_w = hand_asset.shape[:2]
        left = int(round(tip_x)) - tip_offset[0]
        top = int(round(tip_y)) - tip_offset[1]

        x1 = max(0, left)
        y1 = max(0, top)
        x2 = min(frame_w, left + asset_w)
        y2 = min(frame_h, top + asset_h)
        if x1 >= x2 or y1 >= y2:
            return

        sx1 = x1 - left
        sy1 = y1 - top
        sx2 = sx1 + (x2 - x1)
        sy2 = sy1 + (y2 - y1)
        asset_portion = hand_asset[sy1:sy2, sx1:sx2]
        alpha = asset_portion[:, :, 3:4].astype(np.float32) / 255.0
        region = frame[y1:y2, x1:x2].astype(np.float32)
        frame[y1:y2, x1:x2] = (
            asset_portion[:, :, :3].astype(np.float32) * alpha
            + region * (1.0 - alpha)
        ).astype(np.uint8)

    @staticmethod
    def animation_mode(scene_index: int) -> str:
        """Devuelve el modo de revelado determinista para ``scene_index``.

        Los cuatro modos orgánicos rotan sin repetirse dos escenas seguidas y
        cada cinco escenas se intercala un respiro ``ambient_wash`` sin mano.
        """

        index = max(0, int(scene_index))
        if index % 5 == 4:
            return AMBIENT_MODE
        return ANIMATION_MODES[index % len(ANIMATION_MODES)]

    @staticmethod
    def _organic_noise(
        width: int,
        height: int,
        scene_index: int,
        weight: float = 0.08,
    ) -> np.ndarray:
        """Ruido suave de baja frecuencia, determinista por escena.

        Genera una matriz pequeña con una semilla derivada de ``scene_index`` y
        la reescala con interpolación cúbica. El resultado se centra en cero y
        se pondera (~0.08) para deformar los frentes de revelado sin romper la
        máscara.
        """

        rng = np.random.default_rng(10_000 + int(scene_index))
        small_h = 4 + (int(scene_index) % 3)
        small_w = 5 + (int(scene_index) % 4)
        small = rng.random((small_h, small_w), dtype=np.float32)
        field = cv2.resize(
            small,
            (width, height),
            interpolation=cv2.INTER_CUBIC,
        )
        field = cv2.GaussianBlur(field, (0, 0), 1.5)
        field = np.clip(field, 0.0, 1.0)
        return ((field - 0.5) * (2.0 * weight)).astype(np.float32)

    @staticmethod
    def _reveal_mask(
        threshold_map: np.ndarray,
        fraction: float,
        noise: np.ndarray,
        *,
        softness: float = 0.12,
    ) -> np.ndarray:
        """Convierte un mapa de umbrales en una máscara de revelado suave."""

        if fraction <= 0.0:
            return np.zeros_like(threshold_map, dtype=np.float32)
        position = min(1.0, float(fraction)) * (1.0 + 2.0 * softness)
        return np.clip(
            (position - threshold_map + noise) / softness,
            0.0,
            1.0,
        ).astype(np.float32)

    @classmethod
    def _zone_field(
        cls,
        illustration: np.ndarray,
        width: int,
        height: int,
        scene_index: int,
    ) -> tuple[np.ndarray, list[tuple[float, float]]]:
        """Segmenta la ilustración en ~7 regiones orgánicas y las ordena.

        Usa k-means rápido sobre una versión reducida (color + posición) y
        ordena las regiones de fondo claro a detalles oscuros. Devuelve el mapa
        de rangos y los centroides para que la mano recorra cada zona.
        """

        scale_w = max(24, int(width * 0.12))
        scale_h = max(24, int(height * 0.12))
        small = cv2.resize(
            illustration,
            (scale_w, scale_h),
            interpolation=cv2.INTER_AREA,
        )
        ys, xs = np.mgrid[0:scale_h, 0:scale_w]
        features = np.stack(
            [
                xs.astype(np.float32) / max(1, scale_w - 1),
                ys.astype(np.float32) / max(1, scale_h - 1),
                small[:, :, 0].astype(np.float32) / 255.0,
                small[:, :, 1].astype(np.float32) / 255.0,
                small[:, :, 2].astype(np.float32) / 255.0,
            ],
            axis=-1,
        ).reshape(-1, 5)
        k = int(min(7, features.shape[0]))
        cv2.setRNGSeed(2_000 + int(scene_index))
        criteria = (
            cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER,
            20,
            1.0,
        )
        _, labels, _ = cv2.kmeans(
            features,
            k,
            None,
            criteria,
            3,
            cv2.KMEANS_PP_CENTERS,
        )
        labels = labels.reshape(scale_h, scale_w)
        luminance = small.astype(np.float32).mean(axis=2)
        means = [
            float(luminance[labels == label].mean())
            if np.any(labels == label)
            else 0.0
            for label in range(k)
        ]
        order = list(np.argsort(means)[::-1])  # fondo claro → detalles oscuros
        rank_by_label = np.zeros(k, dtype=np.float32)
        for rank, label in enumerate(order, start=0):
            rank_by_label[label] = rank / max(1, k - 1)
        rank_map = rank_by_label[labels]
        rank_map = cv2.resize(
            rank_map,
            (width, height),
            interpolation=cv2.INTER_CUBIC,
        )
        sigma = max(1.0, min(width, height) * 0.006)
        rank_map = cv2.GaussianBlur(rank_map, (0, 0), sigma)
        rank_map = np.clip(rank_map, 0.0, 1.0).astype(np.float32)

        centroids: list[tuple[float, float]] = []
        for label in order:
            region_y, region_x = np.nonzero(labels == label)
            if len(region_x) == 0:
                continue
            cx = float(region_x.mean()) / max(1, scale_w - 1) * (width - 1)
            cy = float(region_y.mean()) / max(1, scale_h - 1) * (height - 1)
            centroids.append((cx, cy))
        return rank_map, centroids

    @staticmethod
    def _radial_field(width: int, height: int) -> np.ndarray:
        """Distancia radial normalizada desde el centro del lienzo."""

        ys = np.arange(height, dtype=np.float32)[:, None] - (height - 1) / 2.0
        xs = np.arange(width, dtype=np.float32)[None, :] - (width - 1) / 2.0
        distance = np.sqrt(ys * ys + xs * xs)
        maximum = float(np.max(distance)) or 1.0
        return (distance / maximum).astype(np.float32)

    @staticmethod
    def _horizontal_field(width: int, height: int) -> np.ndarray:
        """Frente horizontal de arriba hacia abajo."""

        row = (np.arange(height, dtype=np.float32) / max(1, height - 1))[:, None]
        return np.repeat(row, width, axis=1).astype(np.float32)

    @staticmethod
    def _diagonal_field(width: int, height: int) -> np.ndarray:
        """Frente diagonal suave usado por el modo simultáneo."""

        ys = np.arange(height, dtype=np.float32)[:, None]
        xs = np.arange(width, dtype=np.float32)[None, :]
        return ((ys + xs) / float(max(1, width + height))).astype(np.float32)

    @staticmethod
    def _zone_tip(
        centroids: list[tuple[float, float]],
        fraction: float,
        width: int,
        height: int,
    ) -> tuple[float, float]:
        """Interpola la punta de la mano a lo largo de las zonas reveladas."""

        if not centroids:
            return width / 2.0, height / 2.0
        count = len(centroids)
        position = min(max(fraction, 0.0), 0.9999) * count
        index = int(position) % count
        next_index = (index + 1) % count
        t = position - int(position)
        t = t * t * (3.0 - 2.0 * t)
        x = centroids[index][0] * (1.0 - t) + centroids[next_index][0] * t
        y = centroids[index][1] * (1.0 - t) + centroids[next_index][1] * t
        return x, y

    @staticmethod
    def _spiral_tip(
        fraction: float,
        width: int,
        height: int,
        *,
        turns: float = 2.0,
    ) -> tuple[float, float]:
        """Espiral suave desde el centro hacia los bordes."""

        radius = min(max(fraction, 0.0), 1.0) * 0.52 * min(width, height)
        angle = fraction * turns * 2.0 * math.pi - math.pi / 2.0
        return (
            width / 2.0 + radius * math.cos(angle),
            height / 2.0 + radius * math.sin(angle),
        )

    @staticmethod
    def _brush_tip(
        fraction: float,
        width: int,
        height: int,
        *,
        sweeps: float = 5.0,
    ) -> tuple[float, float]:
        """Pinceladas horizontales amplias en vaivén."""

        phase = fraction * sweeps
        triangle = 1.0 - abs((phase % 2.0) - 1.0)
        return triangle * (width - 1), fraction * (height - 1)

    @staticmethod
    def _ken_burns(frame: np.ndarray, zoom: float) -> np.ndarray:
        """Aplica un micro-zoom Ken Burns centrado sin deformar la imagen."""

        if zoom <= 1.0001:
            return frame.copy()
        height, width = frame.shape[:2]
        crop_w = max(1, int(round(width / zoom)))
        crop_h = max(1, int(round(height / zoom)))
        x0 = max(0, (width - crop_w) // 2)
        y0 = max(0, (height - crop_h) // 2)
        crop = frame[y0 : y0 + crop_h, x0 : x0 + crop_w]
        return cv2.resize(crop, (width, height), interpolation=cv2.INTER_LANCZOS4)

    @staticmethod
    def _compose_simultaneous(
        canvas_float: np.ndarray,
        illustration_float: np.ndarray,
        mask: np.ndarray,
        ink_fade: float = 1.0,
    ) -> np.ndarray:
        """Coloca el color detrás de la tinta ya trazada."""

        base = canvas_float * (1.0 - mask[..., None]) + illustration_float * mask[
            ..., None
        ]
        ink = np.clip(
            (255.0 - canvas_float.mean(axis=2)) / 219.0,
            0.0,
            1.0,
        ) * ink_fade
        ink = ink[..., None]
        return (base * (1.0 - ink) + canvas_float * ink).astype(np.uint8)

    def _iter_ambient_frames(
        self,
        illustration_resized: np.ndarray,
        *,
        draw_frames: int,
        rest_frames: int,
        width: int,
        height: int,
        scene_index: int,
    ) -> Iterator[np.ndarray]:
        """Respiro visual: color suave sin mano y micro-zoom Ken Burns."""

        total_frames = max(1, draw_frames + rest_frames)
        illustration_float = illustration_resized.astype(np.float32)
        threshold = self._radial_field(width, height)
        noise = self._organic_noise(width, height, scene_index)
        for index in range(draw_frames):
            fraction = (index + 1) / float(max(1, draw_frames))
            mask = self._reveal_mask(
                threshold,
                fraction,
                noise,
                softness=0.18,
            )
            frame = (
                255.0 * (1.0 - mask[..., None])
                + illustration_float * mask[..., None]
            ).astype(np.uint8)
            zoom = 1.0 + 0.035 * ((index + 1) / total_frames)
            yield self._ken_burns(frame, zoom)
        for index in range(rest_frames):
            progress = (draw_frames + index + 1) / total_frames
            zoom = 1.0 + 0.035 * progress
            yield self._ken_burns(illustration_resized, zoom)

    def _iter_frames(
        self,
        illustration_resized: np.ndarray,
        edges: np.ndarray,
        hand_asset: Optional[np.ndarray],
        *,
        hand_tip_offset: tuple[int, int],
        contour_frames: int,
        color_frames: int,
        rest_frames: int,
        width: int,
        height: int,
        mode: str = "zones",
        scene_index: int = 0,
    ) -> Iterator[np.ndarray]:
        """Genera los frames uno a uno, sin acumularlos en memoria."""

        draw_frames = contour_frames + color_frames
        if mode == AMBIENT_MODE:
            yield from self._iter_ambient_frames(
                illustration_resized,
                draw_frames=draw_frames,
                rest_frames=rest_frames,
                width=width,
                height=height,
                scene_index=scene_index,
            )
            return

        canvas = np.full((height, width, 3), 255, dtype=np.uint8)
        last_x = float(hand_tip_offset[0])
        last_y = float(hand_tip_offset[1])
        simultaneous = mode == "simultaneous"

        threshold_map: np.ndarray | None = None
        zone_centroids: list[tuple[float, float]] = []
        if color_frames > 0 or (simultaneous and contour_frames > 0):
            if mode == "zones":
                threshold_map, zone_centroids = self._zone_field(
                    illustration_resized,
                    width,
                    height,
                    scene_index,
                )
            elif mode == "radial":
                threshold_map = self._radial_field(width, height)
            elif mode == "horizontal_brush":
                threshold_map = self._horizontal_field(width, height)
            else:
                threshold_map = self._diagonal_field(width, height)
        noise = (
            self._organic_noise(width, height, scene_index)
            if threshold_map is not None
            else None
        )

        # --- Fase 1: trazado acumulativo de contornos ---
        chunks = self._build_contour_chunks(edges, height, contour_frames)
        chunk_count = len(chunks)
        for index in range(contour_frames):
            if chunk_count:
                start = (index * chunk_count) // max(1, contour_frames)
                end = ((index + 1) * chunk_count) // max(1, contour_frames)
                if index == 0 and end == start:
                    end = min(chunk_count, start + 1)
                for segment in chunks[start:end]:
                    cv2.polylines(
                        canvas,
                        [segment.reshape(-1, 1, 2)],
                        False,
                        INK_COLOR,
                        thickness=2,
                        lineType=cv2.LINE_AA,
                    )
                    last_x = float(segment[-1][0])
                    last_y = float(segment[-1][1])
            if simultaneous and threshold_map is not None and noise is not None:
                lag = 0.2 * contour_frames
                span = max(1.0, contour_frames - lag)
                fraction = min(
                    0.6,
                    max(0.0, (index - lag) / span) * 0.6,
                )
                mask = self._reveal_mask(threshold_map, fraction, noise)
                frame = self._compose_simultaneous(
                    canvas.astype(np.float32),
                    illustration_resized.astype(np.float32),
                    mask,
                )
            else:
                frame = canvas.copy()
            self._overlay_hand(
                frame, hand_asset, last_x, last_y, hand_tip_offset
            )
            yield frame

        # --- Fase 2: coloreado orgánico según el modo ---
        if color_frames > 0 and threshold_map is not None and noise is not None:
            illustration_float = illustration_resized.astype(np.float32)
            canvas_float = canvas.astype(np.float32)
            start_fraction = 0.6 if simultaneous else 0.0
            for index in range(color_frames):
                frac = start_fraction + (1.0 - start_fraction) * (
                    (index + 1) / float(color_frames)
                )
                mask = self._reveal_mask(threshold_map, frac, noise)
                if simultaneous:
                    ink_fade = max(0.0, 1.0 - (index + 1) / float(color_frames))
                    frame = self._compose_simultaneous(
                        canvas_float,
                        illustration_float,
                        mask,
                        ink_fade,
                    )
                else:
                    frame = (
                        canvas_float * (1.0 - mask[..., None])
                        + illustration_float * mask[..., None]
                    ).astype(np.uint8)

                if mode == "zones":
                    last_x, last_y = self._zone_tip(
                        zone_centroids,
                        frac,
                        width,
                        height,
                    )
                elif mode == "horizontal_brush":
                    last_x, last_y = self._brush_tip(frac, width, height)
                else:
                    last_x, last_y = self._spiral_tip(frac, width, height)
                self._overlay_hand(
                    frame, hand_asset, last_x, last_y, hand_tip_offset
                )
                yield frame

        # --- Reposo final: la mano sale y queda la ilustración limpia ---
        exit_frames = min(rest_frames, int(round(0.35 * self.fps)))
        if exit_frames > 0:
            asset_w = hand_asset.shape[1] if hand_asset is not None else 512
            asset_h = hand_asset.shape[0] if hand_asset is not None else 512
            end_x = float(width + asset_w - hand_tip_offset[0])
            end_y = float(height + asset_h - hand_tip_offset[1])
            for index in range(exit_frames):
                progress = (index + 1) / float(max(1, exit_frames))
                smooth = progress * progress * (3.0 - 2.0 * progress)
                tip_x = last_x + (end_x - last_x) * smooth
                tip_y = last_y + (end_y - last_y) * smooth
                frame = illustration_resized.copy()
                self._overlay_hand(
                    frame, hand_asset, tip_x, tip_y, hand_tip_offset
                )
                yield frame

        clean_frames = max(0, rest_frames - exit_frames)
        for _ in range(clean_frames):
            yield illustration_resized.copy()

    async def _write_frames(
        self,
        process: asyncio.subprocess.Process,
        frames: Iterator[np.ndarray],
    ) -> None:
        """Escribe cada frame rgb24 directamente al pipe de FFmpeg."""

        if process.stdin is None:  # pragma: no cover - configuración inválida
            raise AnimatorError("FFmpeg no tiene stdin disponible")
        for frame in frames:
            process.stdin.write(
                np.ascontiguousarray(frame, dtype=np.uint8).tobytes()
            )
            await process.stdin.drain()

    async def render(
        self,
        illustration_path: Path,
        audio_duration: float,
        output_path: Path,
        *,
        width: int = 1920,
        height: int = 1080,
        scene_index: int = 0,
    ) -> Path:
        """Renderiza el vídeo de mano dibujando la ilustración.

        Args:
            illustration_path: PNG limpio a pantalla completa de la ilustración.
            audio_duration: Duración total de la voz.
            output_path: MP4 de salida.
            width: Ancho final (1920 para 16:9, 1080 para 9:16).
            height: Alto final (1080 para 16:9, 1920 para 9:16).
            scene_index: Índice de la escena; selecciona el modo orgánico de
                revelado y el respiro visual cada cinco escenas.

        Returns:
            Ruta del vídeo MP4 generado.

        Raises:
            AnimatorError: Si falla la lectura, la generación o FFmpeg.
        """

        if not illustration_path.exists():
            raise AnimatorError(f"Ilustración inexistente: {illustration_path}")

        illustration_bgr = cv2.imread(str(illustration_path), cv2.IMREAD_COLOR)
        if illustration_bgr is None:
            raise AnimatorError(f"No se pudo leer la ilustración: {illustration_path}")

        illustration_rgb = cv2.cvtColor(illustration_bgr, cv2.COLOR_BGR2RGB)
        illustration_resized = cv2.resize(
            illustration_rgb,
            (width, height),
            interpolation=cv2.INTER_LANCZOS4,
        )
        edges = self._extract_edges(illustration_resized)
        hand_asset, hand_tip_offset = self._prepare_hand_asset(
            self._load_hand_asset(self.hand_asset),
            width,
            height,
        )

        draw_duration = self.calculate_draw_duration(audio_duration)
        total_frames = max(1, int(round(max(0.0, audio_duration) * self.fps)))
        draw_frames = min(
            total_frames,
            max(1, int(round(draw_duration * self.fps))),
        )
        contour_frames = min(draw_frames, max(1, int(round(draw_frames * 0.6))))
        color_frames = max(0, draw_frames - contour_frames)
        rest_frames = max(0, total_frames - draw_frames)

        frames = self._iter_frames(
            illustration_resized,
            edges,
            hand_asset,
            hand_tip_offset=hand_tip_offset,
            contour_frames=contour_frames,
            color_frames=color_frames,
            rest_frames=rest_frames,
            width=width,
            height=height,
            mode=self.animation_mode(scene_index),
            scene_index=scene_index,
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            self.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(self.fps),
            "-i",
            "pipe:0",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            str(self.crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output_path),
        ]

        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        assert process.stderr is not None
        stderr_task = asyncio.create_task(process.stderr.read())
        try:
            await asyncio.wait_for(
                self._write_frames(process, frames),
                timeout=self.timeout,
            )
        except asyncio.TimeoutError as exc:
            process.kill()
            await process.wait()
            stderr_task.cancel()
            raise AnimatorError("Tiempo de animación excedido") from exc
        except (BrokenPipeError, ConnectionResetError) as exc:
            process.kill()
            await process.wait()
            stderr_task.cancel()
            raise AnimatorError("Error de pipe al exportar animación") from exc
        except Exception:
            process.kill()
            await process.wait()
            stderr_task.cancel()
            raise
        finally:
            if process.stdin is not None and not process.stdin.is_closing():
                process.stdin.close()

        try:
            stderr = await asyncio.wait_for(stderr_task, timeout=10.0)
        except (asyncio.TimeoutError, asyncio.CancelledError):  # pragma: no cover
            stderr = b""
        returncode = await process.wait()
        if returncode != 0:
            raise AnimatorError(
                "FFmpeg falló al exportar animación: "
                f"{stderr.decode(errors='replace')}"
            )

        if not output_path.exists() or output_path.stat().st_size == 0:
            raise AnimatorError(f"FFmpeg no generó el vídeo {output_path.name}")

        logger.info(
            "Animación generada: %s (%d frames, %.1f s)",
            output_path.name,
            total_frames,
            audio_duration,
        )
        return output_path

    @staticmethod
    async def quick_test(
        illustration_path: Path,
        audio_duration: float,
        output_path: Path,
        *,
        ffmpeg_bin: str = "ffmpeg",
        width: int = 1920,
        height: int = 1080,
    ) -> bool:
        """Versión simplificada para pruebas rápidas.

        Devuelve ``True`` si el vídeo se generó sin errores.
        """

        animator = DrawingHandAnimator(
            ffmpeg_bin=ffmpeg_bin, timeout=300, crf=22, hand_asset=HAND_ASSET_PATH
        )
        try:
            await animator.render(
                illustration_path,
                audio_duration,
                output_path,
                width=width,
                height=height,
            )
            return True
        except Exception as exc:  # pragma: no cover - utilidad de diagnóstico
            logger.error("quick_test falló: %s", exc)
            return False

    async def render_static_card(
        self,
        illustration_path: Path,
        duration: float,
        output_path: Path,
        *,
        width: int = 1920,
        height: int = 1080,
        fade_in: float = 0.2,
    ) -> Path:
        """Genera un clip MP4 estático a partir de una tarjeta o cita.

        La mano permanece fuera del encuadre para no tapar el texto de las
        placas de cita ni de la tarjeta de cierre.

        Args:
            illustration_path: PNG de la ilustración o placa.
            duration: Duración del clip en segundos.
            output_path: Ruta de salida (MP4).
            width: Ancho de salida.
            height: Alto de salida.
            fade_in: Segundos de fade-in inicial (reservado).

        Returns:
            Ruta del vídeo MP4 generado.
        """

        del fade_in
        if not illustration_path.exists():
            raise AnimatorError(f"Ilustración inexistente: {illustration_path}")

        illustration_bgr = cv2.imread(str(illustration_path), cv2.IMREAD_COLOR)
        if illustration_bgr is None:
            raise AnimatorError(f"No se pudo leer la ilustración: {illustration_path}")

        illustration_rgb = cv2.cvtColor(illustration_bgr, cv2.COLOR_BGR2RGB)
        illustration_resized = cv2.resize(
            illustration_rgb,
            (width, height),
            interpolation=cv2.INTER_LANCZOS4,
        )

        output_path = output_path.with_suffix(".mp4")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        still_path = output_path.with_suffix(".static.png")
        cv2.imwrite(
            str(still_path),
            cv2.cvtColor(illustration_resized, cv2.COLOR_RGB2BGR),
        )
        try:
            await run_command(
                [
                    self.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-loop",
                    "1",
                    "-framerate",
                    str(self.fps),
                    "-i",
                    str(still_path),
                    "-t",
                    f"{max(0.1, float(duration)):.3f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    str(self.crf),
                    "-r",
                    str(self.fps),
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(output_path),
                ],
                timeout=self.timeout,
            )
        finally:
            still_path.unlink(missing_ok=True)

        if not output_path.exists() or output_path.stat().st_size == 0:
            raise AnimatorError(f"FFmpeg no generó la tarjeta {output_path.name}")
        return output_path
