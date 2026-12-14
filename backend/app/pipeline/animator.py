"""Motor de animación propio: mano dibujando sobre lienzo blanco.

Implementa dos fases durante ``draw_duration`` (85 % del audio):

1. **Fase de contornos** (60 %): trazado acumulativo de los bordes reales de la
   ilustración con OpenCV. La tinta se dibuja permanentemente sobre un lienzo
   blanco y la mano sigue el último punto trazado.
2. **Fase de color** (40 %): revelado vectorizado del color original mediante
   una máscara diagonal suave, sin bucles por fila en Python.

El último 15 % del audio muestra la escena completa: la mano se desliza fuera
de cámara por la esquina inferior derecha durante los primeros 0.35 s y el resto
de frames son la ilustración limpia.

El motor envía cada frame directamente por ``stdin`` a ``ffmpeg`` en rawvideo
para consumir poca RAM y evitar acumular fotogramas en memoria.

El asset ``drawing_hand.png`` vive en ``backend/app/assets/`` y representa una
mano sosteniendo un estilógrafo fino. La punta del lápiz está registrada en la
constante :data:`HAND_TIP_OFFSET`, que permite alinearla exactamente sobre el
punto que se está dibujando.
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

# Coordenada exacta de la punta del lápiz dentro del sprite 512x512.
HAND_TIP_OFFSET = (12, 12)

# Proporción del sprite respecto al ancho del lienzo.
HAND_WIDTH_RATIO_LANDSCAPE = 0.22
HAND_WIDTH_RATIO_PORTRAIT = 0.32

# Tinta marrón oscura usada para el trazado de contornos.
INK_COLOR = (45, 35, 28)


class AnimatorError(RuntimeError):
    """Error controlado del motor de animación."""


class DrawingHandAnimator:
    """Genera un vídeo de mano dibujando la ilustración.

    La animación consta de dos fases durante ``draw_duration``:

    1. **Fase de contornos** (60 % del tiempo): se extraen los bordes de la
       ilustración con OpenCV y se dibujan progresivamente sobre un lienzo
       blanco. La punta del lápiz (asset ``drawing_hand.png``) sigue cada trazo.
    2. **Fase de color** (40 % del tiempo): se revela el color completo de la
       ilustración original mediante un frente diagonal suave guiado por la mano.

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

        # LANCZOS puede dejar un halo casi transparente por encima/izquierda de
        # la punta. Lo eliminamos para que el píxel registrado sea exactamente
        # el extremo superior izquierdo del sprite y la punta coincida con el
        # punto del trazo.
        if 0 <= tip_y < target_height:
            resized[:tip_y, :, 3] = 0
        if 0 <= tip_x < target_width:
            resized[:, :tip_x, 3] = 0
        if 0 <= tip_y < target_height and 0 <= tip_x < target_width:
            resized[tip_y, tip_x, :3] = (48, 45, 43)
            resized[tip_y, tip_x, 3] = 255

        return resized, (tip_x, tip_y)

    @staticmethod
    def _extract_edges(image_rgb: np.ndarray) -> np.ndarray:
        """Extrae los bordes de una ilustración RGB con Canny.

        No se invierte la imagen de bordes: ``findContours`` espera las líneas
        blancas sobre fondo negro.
        """

        gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
        blurred = cv2.GaussianBlur(gray, (3, 3), 0)
        return cv2.Canny(blurred, 40, 120)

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
    ) -> Iterator[np.ndarray]:
        """Genera los frames uno a uno, sin acumularlos en memoria."""

        canvas = np.full((height, width, 3), 255, dtype=np.uint8)
        last_x = float(hand_tip_offset[0])
        last_y = float(hand_tip_offset[1])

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
            frame = canvas.copy()
            self._overlay_hand(
                frame, hand_asset, last_x, last_y, hand_tip_offset
            )
            yield frame

        # --- Fase 2: coloreado suave vectorizado ---
        if color_frames > 0:
            diag = np.add.outer(
                np.arange(height, dtype=np.float32),
                np.arange(width, dtype=np.float32),
            ) / float(width + height)
            illustration_float = illustration_resized.astype(np.float32)
            canvas_float = canvas.astype(np.float32)
            sweeps = 4.0
            for index in range(color_frames):
                frac = (index + 1) / float(color_frames)
                alpha = np.clip((frac * 1.15 - diag) / 0.12, 0.0, 1.0)[
                    ..., None
                ]
                frame = (
                    canvas_float * (1.0 - alpha) + illustration_float * alpha
                ).astype(np.uint8)

                front = frac * float(width + height)
                x_min = max(0.0, front - height)
                x_max = min(float(width), front)
                if x_max <= x_min:
                    tip_x = min(max(front / 2.0, 0.0), float(width - 1))
                else:
                    zigzag = abs(
                        math.sin(
                            index * math.pi * sweeps / float(max(1, color_frames))
                        )
                    )
                    tip_x = x_min + (x_max - x_min) * zigzag
                tip_y = front - tip_x
                last_x = tip_x
                last_y = tip_y
                self._overlay_hand(
                    frame, hand_asset, tip_x, tip_y, hand_tip_offset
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
    ) -> Path:
        """Renderiza el vídeo de mano dibujando la ilustración.

        Args:
            illustration_path: PNG limpio a pantalla completa de la ilustración.
            audio_duration: Duración total de la voz.
            output_path: MP4 de salida.
            width: Ancho final (1920 para 16:9, 1080 para 9:16).
            height: Alto final (1080 para 16:9, 1920 para 9:16).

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
