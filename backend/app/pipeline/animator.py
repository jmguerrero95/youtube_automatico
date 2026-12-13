"""Wrapper robusto de whiteboard-animator y tarjetas estáticas."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from ..utils.media import MediaProcessError, run_command

logger = logging.getLogger(__name__)


class AnimatorError(RuntimeError):
    """Error controlado del motor de animación."""


class WhiteboardAnimator:
    """Ejecuta whiteboard-animator y normaliza sus clips."""

    def __init__(
        self,
        binary: str = "whiteboard-animate",
        *,
        ffmpeg_bin: str = "ffmpeg",
        timeout: float = 900.0,
        quality: str = "medium",
    ) -> None:
        """Configura el motor.

        Args:
            binary: Ejecutable ``whiteboard-animate``.
            ffmpeg_bin: FFmpeg para normalizar duración y resolución.
            timeout: Timeout por animación.
            quality: Calidad aceptada por whiteboard-animator.
        """

        self.binary = binary
        self.ffmpeg_bin = ffmpeg_bin
        self.timeout = timeout
        self.quality = quality

    @staticmethod
    def calculate_draw_duration(audio_duration: float) -> float:
        """Calcula el 85% de dibujo, con mínimo de 2 segundos.

        Args:
            audio_duration: Duración del audio en segundos.

        Returns:
            Duración de dibujo redondeada a centésimas.
        """

        return max(2.0, round(max(0.0, audio_duration) * 0.85, 2))

    def _ensure_binary(self) -> None:
        """Valida que el ejecutable exista."""

        if not shutil.which(self.binary) and not Path(self.binary).exists():
            raise AnimatorError(
                "whiteboard-animate no está instalado. Ejecute "
                "`pip install whiteboard-animator`."
            )

    async def render(
        self,
        image_path: Path,
        audio_duration: float,
        output_path: Path,
        *,
        width: int = 1920,
        height: int = 1080,
    ) -> Path:
        """Anima una ilustración y la ajusta a la duración del audio.

        Args:
            image_path: PNG limpio de entrada.
            audio_duration: Duración total de la voz.
            output_path: MP4 de salida.
            width: Ancho final.
            height: Alto final.

        Returns:
            Ruta del vídeo normalizado.

        Raises:
            AnimatorError: Si falla el CLI o la normalización.
        """

        if not image_path.exists():
            raise AnimatorError(f"Imagen inexistente: {image_path}")
        if audio_duration <= 0:
            raise AnimatorError("La duración de audio debe ser positiva")
        self._ensure_binary()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        draw_duration = self.calculate_draw_duration(audio_duration)
        intermediate = output_path.with_name(f"{output_path.stem}.draw.mp4")
        command = [
            self.binary,
            str(image_path),
            "--duration",
            f"{draw_duration:.2f}",
            "-o",
            str(intermediate),
        ]
        if self.quality in {"low", "medium", "high"}:
            command.extend(["--quality", self.quality])
        try:
            await run_command(command, timeout=self.timeout)
        except MediaProcessError as exc:
            raise AnimatorError(f"whiteboard-animate falló: {exc}") from exc
        if not intermediate.exists() or intermediate.stat().st_size == 0:
            raise AnimatorError("whiteboard-animate no produjo ningún vídeo")

        # Se clona el último fotograma lo suficiente y se recorta a la
        # duración exacta del audio. Así también se corrige cualquier clip
        # que whiteboard-animator entregue más corto de lo solicitado.
        hold_duration = max(audio_duration, 0.1)
        video_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=white,"
            "setsar=1,fps=30,"
            f"tpad=stop_mode=clone:stop_duration={hold_duration:.3f},"
            f"trim=duration={audio_duration:.3f},setpts=PTS-STARTPTS,"
            "format=yuv420p"
        )
        try:
            await run_command(
                [
                    self.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(intermediate),
                    "-vf",
                    video_filter,
                    "-an",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "20",
                    "-r",
                    "30",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(output_path),
                ],
                timeout=max(120.0, self.timeout),
            )
        except MediaProcessError as exc:
            raise AnimatorError(f"No se pudo normalizar el clip animado: {exc}") from exc
        finally:
            intermediate.unlink(missing_ok=True)
        if not output_path.exists() or output_path.stat().st_size == 0:
            raise AnimatorError("El clip animado quedó vacío")
        return output_path

    async def render_static_card(
        self,
        image_path: Path,
        duration: float,
        output_path: Path,
        *,
        width: int = 1920,
        height: int = 1080,
        fade_in: float = 0.6,
    ) -> Path:
        """Convierte una placa fija en un clip con aparición suave.

        Args:
            image_path: Imagen de la placa.
            duration: Duración total.
            output_path: MP4 de salida.
            width: Ancho final.
            height: Alto final.
            fade_in: Segundos de aparición suave.

        Returns:
            Ruta del clip.
        """

        if not image_path.exists():
            raise AnimatorError(f"Placa inexistente: {image_path}")
        if duration <= 0:
            raise AnimatorError("La duración de la placa debe ser positiva")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fade = min(fade_in, max(0.1, duration / 3))
        video_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=white,"
            "setsar=1,fps=30,"
            f"fade=t=in:st=0:d={fade:.2f},format=yuv420p"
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
                    "30",
                    "-i",
                    str(image_path),
                    "-t",
                    f"{duration:.3f}",
                    "-vf",
                    video_filter,
                    "-an",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "20",
                    "-r",
                    "30",
                    "-pix_fmt",
                    "yuv420p",
                    str(output_path),
                ],
                timeout=max(120.0, self.timeout),
            )
        except MediaProcessError as exc:
            raise AnimatorError(f"No se pudo generar la placa: {exc}") from exc
        if not output_path.exists() or output_path.stat().st_size == 0:
            raise AnimatorError("La placa quedó vacía")
        return output_path
