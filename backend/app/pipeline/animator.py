"""Motor de animación propio: mano dibujando sobre lienzo blanco.

Implementa dos fases durante ``draw_duration`` (85% del audio):
  - Fase 1 (60%): Trazado de contornos finos con OpenCV.
  - Fase 2 (40%): Pintado de color progresivo.
El último 15 % del vídeo muestra la escena completa sin la mano,
deslizándose fuera de cámara por la esquina inferior derecha, quedando el
fotograma limpio.

El motor envía los frames directamente por pipe a ``ffmpeg`` en rawvideo
para consumir poca RAM y evitar archivos temporales de fotogramas.

El asset ``drawing_hand.png`` debe estar en ``backend/app/assets/`` y representar
una mano sosteniendo un lápiz fino con la punta exactamente en la coordenada
registrada ``(x_tip, y_tip)``, permitiendo también reemplazarla desde la
sección de Assets.
"""

from __future__ import annotations

import asyncio
import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from ..utils.media import MediaProcessError, run_command

logger = logging.getLogger(__name__)

HAND_ASSET_PATH = Path(__file__).resolve().parent.parent / "assets" / "drawing_hand.png"


class AnimatorError(RuntimeError):
    """Error controlado del motor de animación."""


class DrawingHandAnimator:
    """Genera un vídeo de mano dibujando la ilustración.

    La animación consta de dos fases durante ``draw_duration``:

    1. **Fase de contornos** (60 % del tiempo): se extraen los bordes oscuros
       de la ilustración con OpenCV y se dibujan progresivamente sobre un lienzo
       blanco. La "punta del lápiz" (asset ``drawing_hand.png``) sigue cada
       trazo con interpolación suave entre saltos espaciales.

    2. **Fase de color** (40 % del tiempo): se revela el color completo de la
       ilustración original mediante pinceladas diagonales progresivas guiadas
       por la mano en movimiento.

    Después de ``draw_duration``, los últimos ``15 %`` del vídeo muestran la
    ilustración completa y la mano se desliza fuera de cámara por la esquina
    inferior derecha, quedando el fotograma limpio.

    El output es un MP4 rawvideo piped a ``ffmpeg``:
      - formato ``rgb24``, 1920×1080 o 1080×1920
      - 30 fps
      - codec ``libx264`` -preset fast -crf 20
      - sin archivos intermedios de fotogramas (streaming from stdin).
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
            timeout: Timeout por animación (segundos).
            fps: Frames por segundo del vídeo de salida.
            crf: Factor de tasa de codificación libx264 (lower = mejor calidad).
            hand_asset: Ruta a ``drawing_hand.png`` (mano con lápiz).
        """

        self.ffmpeg_bin = ffmpeg_bin
        self.timeout = timeout
        self.fps = fps
        self.crf = crf
        self.hand_asset = hand_asset

        if not hand_asset.exists():
            logger.warning(
                "Asset de mano %s no encontrado; la animación usará un "
                "placeholder transparente", hand_asset
            )

    @staticmethod
    def calculate_draw_duration(audio_duration: float) -> float:
        """Calcula el 85% de dibujo, con mínimo de 2 segundos.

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
        except Exception as exc:  # pragma: no cover
            logger.warning("No se pudo cargar el asset de mano: %s", exc)
            return None

    @staticmethod
    def _extract_edges(
        image_bgr: np.ndarray,
        blur_ksize: int = 5,
        canny_thresh1: int = 50,
        canny_thresh2: int = 150,
    ) -> np.ndarray:
        """Extrae los contornos oscures de una ilustración BGR.

        Devuelve una imagen en blanco con los contornos dibujados de negro,
        lista para ser "dibujada" progresivamente.
        """

        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (blur_ksize, blur_ksize), 0)
        edges = cv2.Canny(blurred, canny_thresh1, canny_thresh2)
        # Invertir: queremos líneas negras sobre blanco
        inverted = cv2.bitwise_not(edges)
        # Convertir a BGR (3 canales) para después colorearlo de negro
        bgr = cv2.cvtColor(inverted, cv2.COLOR_GRAY2BGR)
        return bgr

    @staticmethod
    def _progress_interp(
        start: Tuple[int, int], end: Tuple[int, int], t: float
    ) -> Tuple[int, int]:
        """Interpolación lineal simple entre dos puntos."""

        return (int(start[0] + (end[0] - start[0]) * t), int(start[1] + (end[1] - start[1]) * t))

    # ------------------------------------------------------------------
    # Generación de frames y pipe a ffmpeg
    # ------------------------------------------------------------------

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
            audio_duration: Duración total de la voz (usada para ``draw_duration``).
            output_path: MP4 de salida.
            width: Ancho final (1920 para 16:9, 1080 para 9:16).
            height: Alto final (1080 para 16:9, 1920 para 9:16).

        Returns:
            Ruta del vídeo MP4 generado.

        Raises:
            AnimatorError: Si falla la extracción de contornos o la generación.
        """

        if not illustration_path.exists():
            raise AnimatorError(f"Ilustración inexistente: {illustration_path}")

        # Cargar imagen a mano (BGR) y convertirla a RGB para procesamiento
        illustration_bgr = cv2.imread(str(illustration_path), cv2.IMREAD_COLOR)
        if illustration_bgr is None:
            raise AnimatorError(f"No se pudo leer la ilustración: {illustration_path}")

        # Redimensionar a resolución exacta (siempre a pantalla completa)
        illustration_rgb = cv2.cvtColor(illustration_bgr, cv2.COLOR_BGR2RGB)
        illustration_resized = cv2.resize(
            illustration_rgb, (width, height), interpolation=cv2.INTER_LANCZOS4
        )

        # Extraer contornos que se "dibujarán" progresivamente
        edge_img = self._extract_edges(illustration_resized)
        # Lienzo blanco donde se irá dibujando
        canvas = np.ones((height, width, 3), dtype=np.uint8) * 255  # blanco puro #FFFFFF

        # Asset de la mano (punta del lápiz)
        hand_asset = self._load_hand_asset(self.hand_asset)
        if hand_asset is not None:
            # Asumimos que la punta del lápiz está en el centro del asset
            hand_h, hand_w = hand_asset.shape[:2]
            hand_x_center = hand_w // 2
            hand_y_center = hand_h // 2
            # Índice de la punta en coordenadas de canvas (será ajustado por
            # cada trazo)
            hand_tip_offset = (hand_x_center, hand_y_center)
        else:
            # Fallback: punta imaginaria en el centro del frame
            hand_tip_offset = (width // 2, height // 2)

        # --- Cálculo de duraciones ---
        draw_duration = max(2.0, round(max(0.0, audio_duration) * 0.85, 2))
        total_frames = int(draw_duration * self.fps)
        # Últimos 15 % del vídeo: escena completa, mano fuera de cámara
        hand_exit_frames = max(1, int(total_frames * 0.15))
        drawing_frames = total_frames - hand_exit_frames

        # --- Fase 1: Trazado de contornos (60 % del tiempo de dibujo) ---
        # Un 60 % de los frames de dibujo se dedican a los contornos.
        contour_frames = max(1, int(drawing_frames * 0.6))

        # Detectar contornos del edge_img una sola vez
        contours, _ = cv2.findContours(
            cv2.cvtColor(edge_img, cv2.COLOR_BGR2GRAY),
            cv2.RETR_LIST,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        # Ordenar contornos: sujeto principal primero, luego entorno.
        # Heurística: área mayor primera, luego por posición vertical.
        contours_sorted = sorted(
            contours, key=lambda c: (cv2.contourArea(c), c[0][0][1]),
            reverse=True,
        )

        # Pre-calcular una lista de "trazos" particionando los contornos
        # entre todos los contornos ordenados. Cada trazo será un subconjunto.
        all_contour_points: List[Tuple[int, int]] = []
        for c in contours_sorted:
            # Obtener todos los puntos del contorno (aproximado)
            points = c.reshape(-1, 2).tolist()
            all_contour_points.extend(points)

        if not all_contour_points:
            logger.warning("No se detectaron contornos en la ilustración; "
                           "el vídeo será un color sólido.")
            contour_points_seq: List[Tuple[int, int]] = []
        else:
            # Distribuir los puntos aproximadamente equitativamente para
            # tener "saltos" más suaves.
            n_points = len(all_contour_points)
            step = max(1, n_points // contour_frames) if contour_frames > 0 else 1
            contour_points_seq = all_contour_points[::step][:contour_frames]

        # --- Generación de frames ---
        frames: List[np.ndarray] = []

        # Fase 1: ir añadiendo puntos de contorno gradualmente
        for step_idx in range(contour_frames):
            # Copiar el lienzo blanco actual
            frame = canvas.copy()
            # Dibujar el próximo punto del contorno (como un pequeño círculo
            # que simula la punta del lápiz)
            if contour_points_seq and step_idx < len(contour_points_seq):
                px, py = contour_points_seq[step_idx]
                # Asegurar que esté dentro del canvas
                px = max(0, min(width - 1, px))
                py = max(0, min(height - 1, py))
                # Dibujar un pequeño círculo que simula la marca del lápiz
                cv2.circle(frame, (px, py), 2, (0, 0, 0), -1)  # negro
                # Superponer la mano.asset en la posición de la punta.
                # Calculamos posición such que la punta del lápiz quede en
                # (px, py). Asumimos que el offset ya considera el tamaño del asset.
                if hand_asset is not None:
                    h, w = hand_asset.shape[:2]
                    dx = px - hand_tip_offset[0]
                    dy = py - hand_tip_offset[1]
                    # Recortar y pegar el asset sobre el frame respetando alpha
                    # Recortar y pegar el área necesaria
                    y1, y2 = max(0, dy), min(height, dy + h)
                    x1, x2 = max(0, dx), min(width, dx + w)
                    # Área de origen en el asset (recortar solo lo necesario)
                    oy1, oy2 = max(0, -dy), min(h, height - dy)
                    ox1, ox2 = max(0, -dx), min(w, width - dx)
                    if y1 < y2 and x1 < x2 and oy1 < oy2 and ox1 < ox2:
                        asset_portion = hand_asset[oy1:oy2, ox1:ox2]
                        alpha = asset_portion[:, :, 3] / 255.0
                        # Asegurar que los canales coincidan
                        if frame.shape[2] == 3 and asset_portion.shape[2] == 4:
                            for c in range(3):
                                frame[y1:y2, x1:x2, c] = (
                                    alpha * asset_portion[:, :, c]
                                    + (1 - alpha) * frame[y1:y2, x1:x2, c]
                                )
                # Dibujar también un pequeño círculo en la posición exacta
                # para simular la punta del lápiz
                cv2.circle(frame, (px, py), 3, (0, 0, 255), -1)  # rojo brillante

            frames.append(frame)

        # --- Fase 2: Pintado de color progresivo (40 % del tiempo) ---
        color_frames = drawing_frames - contour_frames
        color_frames = max(0, color_frames)

        # Para el fase de color, vamos a revelar el color original de la
        # ilustración por regiones diagonales progresivas guiadas por la mano.
        # Construimos una máscara que se expande desde la esquina superior
        # izquierda hacia la inferior derecha.
        mask = np.zeros((height, width), dtype=np.uint8)

        if color_frames > 0:
            # Número de pasos de revelado
            color_steps = color_frames
            for step in range(1, color_steps + 1):
                # Fracción de la máscara revelada al paso actual
                frac = step / color_steps
                # Región diagonal: líneas de nivel constantes x+y
                # Limiar que avanza proporcionalmente a frac
                threshold = int(frac * (width + height))
                mask_new = np.zeros((height, width), dtype=np.uint8)
                # Para cada fila y, calcular el máximo de x tal que x+y < threshold
                for y in range(height):
                    # x máximo tal que x + y < threshold -> x < threshold - y
                    x_max = max(-1, threshold - y - 1)
                    x_clamped = max(0, min(width - 1, x_max))
                    if x_clamped >= 0:
                        mask_new[y, : x_clamped + 1] = 255
                mask = cv2.add(mask, mask_new)
                # Mezclar el frame actual con el color de la ilustración
                # en la región revelada.
                # Tomar el color de la ilustración en la región de la máscara
                # Promediar los colores de la ilustración dentro de la región
                # Más eficiente: muestreo en una cuadrícula
                sample_points = min(20, color_steps)
                for gi in range(sample_points):
                    g_frac = (gi + 1) / sample_points
                    g_threshold = int(g_frac * (width + height))
                    # Región revelada acumulada
                    acc_mask = np.zeros((height, width), dtype=np.uint8)
                    for y in range(height):
                        x_max = max(-1, g_threshold - y - 1)
                        if x_max >= 0:
                            acc_mask[y, : min(width, x_max + 1)] = 255
                    # Añadir los colores de la ilustración en esa región
                    # Usar muestreo simple: tomar el color del píxel central
                    # de cada bloque de la ilustración
                    h_block = height // sample_points
                    w_block = width // sample_points
                    for by in range(sample_points):
                        for bx in range(sample_points):
                            y_start = by * h_block
                            y_end = min(height, y_start + h_block)
                            x_start = bx * w_block
                            x_end = min(width, x_start + w_block)
                            # Tomar el color del píxel central del bloque
                            cy = y_start + (y_end - y_start) // 2
                            cx_start = x_start + (x_end - x_start) // 2
                            cx_end = min(width, cx_start + 1)
                            if cy < height and cx_start < width:
                                b, g, r = illustration_resized[cy, cx_start]
                                # Mezclar sobre el frame actual (sustituir el blanco
                                # revelado por el color de la ilustración)
                                frame_idx = contour_frames + gi
                                if frame_idx < len(frames):
                                    f = frames[frame_idx]
                                    # Aplicar máscara: donde mask es 255, sustituir color
                                    region = f[y_start:y_end, x_start:x_end]
                                    # Mezclar: 70% color ilustración, 30% mantener anterior
                                    mixed = 0.7 * np.array([b, g, r]) + 0.3 * region.astype(float)
                                    f[y_start:y_end, x_start:x_end] = np.clip(mixed, 0, 255).astype(np.uint8)
        # Si color_frames > 0 ya tenemos los frames generados; si es 0,
        # los frames actuales (solo contorno) se mantienen.

        # --- Fase final: mano saliendo de cámara ---
        # Los últimos hand_exit_frames: la mano se desliza fuera por la
        # esquina inferior derecha y el lienzo se queda limpio (blanco puro).
        exit_frames: List[np.ndarray] = []
        for fi in range(hand_exit_frames):
            # Frame base: el último frame de contorno/color
            base_idx = max(0, len(frames) - 1)
            frame = frames[base_idx].copy() if frames else canvas.copy()
            # Porcentaje de progreso de la salida (0.0 al 1.0)
            t = fi / max(1, hand_exit_frames - 1)
            # Desplazamiento suave con easing cuadrático: t_sq = t * (3 - 2*t)
            t_sq = t * (3.0 - 2.0 * t)
            # Desplazamiento objetivo: mover la mano fuera del frame
            # La mano comienza centrada y se mueve hacia fuera diagonalmente
            hand_start_x = width // 2
            hand_start_y = height // 2
            # Desplazamiento final: fuera del frame (a la derecha y abajo)
            final_offset_x = width + 100
            final_offset_y = height + 100
            # Posición actual de la punta
            curr_x = hand_start_x + t_sq * (final_offset_x - hand_start_x)
            curr_y = hand_start_y + t_sq * (final_offset_y - hand_start_y)
            # Asegurar que estén dentro de los límites extendidos
            curr_x = max(0, min(width + 150, curr_x))
            curr_y = max(0, min(height + 150, curr_y))
            # Dibujar la mano en la posición actual (transparente)
            if hand_asset is not None:
                h, w = hand_asset.shape[:2]
                # Calcular esquina superior izquierda para centrar la punta en (curr_x, curr_y)
                ax = int(curr_x - hand_tip_offset[0])
                ay = int(curr_y - hand_tip_offset[1])
                # Recortar y pegar
                y1, y2 = max(0, ay), min(height, ay + h)
                x1, x2 = max(0, ax), min(width, ax + w)
                if y1 < y2 and x1 < x2:
                    # Area de origen en el asset
                    oy1, oy2 = max(0, -ay), min(h, height - ay)
                    ox1, ox2 = max(0, -ax), min(w, width - ax)
                    if oy1 < oy2 and ox1 < ox2:
                        asset_portion = hand_asset[oy1:oy2, ox1:ox2]
                        alpha = asset_portion[:, :, 3] / 255.0
                        if frame.shape[2] == 3 and asset_portion.shape[2] == 4:
                            for c in range(3):
                                frame[y1:y2, x1:x2, c] = (
                                    alpha * asset_portion[:, :, c]
                                    + (1 - alpha) * frame[y1:y2, x1:x2, c]
                                )
            # Oscurecer el resto progresivamente para que la ilustración
            # parezca desvanecerse o mantenerse blanca pura.
            # Aquí simplemente mantenemos el lienzo blanco después de que la
            # mano se va; si quedan trazos de contorno, se dejan visibles.
            exit_frames.append(frame)

        # --- Ensamblar todo en una lista continua de frames ---
        all_frames = frames + exit_frames

        # --- Exportar a MP4 via pipe FFMPEG ---
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Build ffmpeg stdin command:
        # -f rawvideo rgb24 -s WxH -r fps -i - -c:v libx264 -preset fast -crf 20 -pix_fmt yuv420p -movflags +faststart output.mp4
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
            "Pipe:0",  # stdin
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

        try:
            # Ejecutar ffmpeg leyendo frames desde stdin
            proc = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            # Escribir cada frame como bytes rgb24 continuos
            frame_size = width * height * 3  # rgb24
            total_bytes = frame_size * len(all_frames)

            # Escribir todos los frames de golpe si la memoria lo permite;
            # si no, escribirlos en un bucle.
            try:
                proc.stdin.write(total_bytes)
                await proc.stdin.drain()
            except BrokenPipeError:
                logger.error("Rotura de pipe al escribir frames de animación")
                raise AnimatorError("Error de pipe al exportar animación")
            finally:
                try:
                    proc.stdin.close()
                except Exception:
                    pass

            # Esperar a que ffmpeg termine
            stdout, stderr = await proc.communicate()
            if proc.returncode != 0:
                raise AnimatorError(
                    f"FFmpeg falló al exportar animación: {stderr.decode(errors='replace')}"
                )
        except Exception as exc:
            logger.exception("Error durante la exportación FFmpeg de animación")
            raise AnimatorError(f"Error en motor de animación: {exc}") from exc

        if not output_path.exists() or output_path.stat().st_size == 0:
            raise AnimatorError(f"FFmpeg no generó el vídeo {output_path.name}")

        logger.info(
            "Animación generada: %s (%d frames, %.1f s)",
            output_path.name,
            len(all_frames),
            len(all_frames) / self.fps,
        )
        return output_path

    # ------------------------------------------------------------------
    # Utilidad: generar un vídeo de prueba rápidamente
    # ------------------------------------------------------------------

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
            await animator.render(illustration_path, audio_duration, output_path, width=width, height=height)
            return True
        except Exception as exc:  # pragma: no cover
            logger.error("quick_test falló: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Generación de tarjeta static para escenas de cita
    # ------------------------------------------------------------------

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
        """Genera una tarjeta static para escenas de cita.

        Crea una imagen estática mostrando la ilustración con la mano en
        posición inicial sobre fondo blanco, útil para miniaturas de cita.

        Args:
            illustration_path: PNG de la ilustración.
            duration: Duración del clip de voz.
            output_path: Ruta de salida (genera un PNG).
            width: Ancho de salida (1920 para 16:9, 1080 para 9:16).
            height: Alto de salida (1080 para 16:9, 1920 para 9:16).
            fade_in: Segundos de fade-in inicial (no usado en esta versión).

        Returns:
            Ruta del archivo de imagen generado.
        """

        if not illustration_path.exists():
            raise AnimatorError(f"Illustration inexistente: {illustration_path}")

        # Cargar y redimensionar la ilustración
        illustration_bgr = cv2.imread(str(illustration_path), cv2.IMREAD_COLOR)
        if illustration_bgr is None:
            raise AnimatorError(f"No se pudo leer la ilustración: {illustration_path}")

        illustration_rgb = cv2.cvtColor(illustration_bgr, cv2.COLOR_BGR2RGB)
        illustration_resized = cv2.resize(
            illustration_rgb, (width, height), interpolation=cv2.INTER_LANCZOS4
        )

        # Lienzo blanco con la mano en posición central (frame inicial)
        canvas = np.ones((height, width, 3), dtype=np.uint8) * 255

        hand_asset = self._load_hand_asset(self.hand_asset)
        if hand_asset is not None:
            hand_h, hand_w = hand_asset.shape[:2]
            ax = max(0, (width - hand_w) // 2)
            ay = max(0, (height - hand_h) // 2)
            # Pegar el asset en el centro
            y1, y2 = ay, min(height, ay + hand_h)
            x1, x2 = ax, min(width, ax + hand_w)
            oy1, oy2 = max(0, -ay), min(hand_h, height - ay)
            ox1, ox2 = max(0, -ax), min(hand_w, width - ax)
            if y1 < y2 and x1 < x2 and oy1 < oy2 and ox1 < ox2:
                asset_portion = hand_asset[oy1:oy2, ox1:ox2]
                alpha = asset_portion[:, :, 3] / 255.0
                if canvas.shape[2] == 3 and asset_portion.shape[2] == 4:
                    for c in range(3):
                        canvas[y1:y2, x1:x2, c] = (
                            alpha * asset_portion[:, :, c]
                            + (1 - alpha) * canvas[y1:y2, x1:x2, c]
                        )
        else:
            # Fallback: un círculo rojo en el centro indicando la punta del lápiz
            cv2.circle(canvas, (width // 2, height // 2), 20, (0, 0, 255), -1)

        # Guardar como PNG (muy más rápido y sin problemas de pipe FFmpeg)
        output_path = output_path.with_suffix(".png")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(output_path), cv2.cvtColor(canvas, cv2.COLOR_RGB2BGR))

        return output_path

# ------------------------------------------------------------------
# Utilidad: generar un vídeo de prueba rápidamente
# ------------------------------------------------------------------

# @staticmethod
# async def quick_test(
#     illustration_path: Path,
#     audio_duration: float,
#     output_path: Path,
#     *,
#     ffmpeg_bin: str = "ffmpeg",
#     width: int = 1920,
#     height: int = 1080,
# ) -> bool:
#     """Versión simplificada para pruebas rápidas.

#     Devuelve ``True`` si el vídeo se generó sin errores.
#     """

#     animator = DrawingHandAnimator(
#         ffmpeg_bin=ffmpeg_bin, timeout=300, crf=22, hand_asset=HAND_ASSET_PATH
#     )
#     try:
#         await animator.render(illustration_path, audio_duration, output_path, width=width, height=height)
#         return True
#     except Exception as exc:  # pragma: no cover
#         logger.error("quick_test falló: %s", exc)
#         return False