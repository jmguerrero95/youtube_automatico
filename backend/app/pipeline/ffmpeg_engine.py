"""Motor FFmpeg de postproducción de baja memoria."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any, Sequence

from ..utils.media import (
    MediaProcessError,
    escape_filter_path,
    probe_duration,
    probe_media,
    run_command,
)

logger = logging.getLogger(__name__)

PARCHMENT_COLOR = "0xF3EAD8"
# ``loudnorm`` puede producir NaN con pasajes de silencio absoluto (por
# ejemplo, citas silenciosas). Se usa un limitador de pico, que es estable
# también con silencio digital y mantiene la voz cálida y sin saturaciones.
VOICE_FILTER = (
    "highpass=f=80,"
    "equalizer=f=180:width_type=o:width=1.5:g=2.5,"
    "acompressor=threshold=-18dB:ratio=2.5:attack=15:release=150,"
    "alimiter=limit=0.95"
)

class FFmpegEngine:
    """Compone clips, concatena y mezcla música sin cargar todo en RAM."""

    def __init__(
        self,
        *,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        timeout: float = 1800.0,
        fonts_dir: str = "/usr/share/fonts",
        music_volume: float = 0.09,
    ) -> None:
        """Configura el motor.

        Args:
            ffmpeg_bin: Ejecutable de FFmpeg.
            ffprobe_bin: Ejecutable de ffprobe.
            timeout: Timeout por operación.
            fonts_dir: Directorio de fuentes para subtítulos quemados.
            music_volume: Volumen por defecto de la música.
        """

        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin
        self.timeout = timeout
        self.fonts_dir = fonts_dir
        self.music_volume = music_volume

    async def probe_duration(self, path: Path) -> float:
        """Mide la duración de un archivo."""

        return await probe_duration(path, self.ffprobe_bin)

    async def probe_media(self, path: Path) -> dict[str, Any]:
        """Inspecciona un archivo con ffprobe."""

        return await probe_media(path, self.ffprobe_bin)

    async def build_clip(
        self,
        video_source: Path,
        audio_path: Path,
        output_path: Path,
        duration: float,
        parchment_path: Path | None = None,
        *,
        seal_path: Path | None = None,
        width: int = 1920,
        height: int = 1080,
        subtitles_path: Path | None = None,
        burn_subtitles: bool = False,
        use_parchment: bool = False,
    ) -> Path:
        """Compone un clip con pergamino, sello, fades, voz y subtítulos.

        Args:
            video_source: Clip animado o placa (fondo blanco).
            audio_path: Voz de la escena.
            output_path: MP4 de salida.
            duration: Duración exacta del clip.
            parchment_path: Textura de pergamino.
            seal_path: Sello PNG opcional.
            width: Ancho de salida.
            height: Alto de salida.
            subtitles_path: SRT para quemar (Shorts).
            burn_subtitles: Activa el quemado de subtítulos.

        Returns:
            Ruta del clip.

        Raises:
            MediaProcessError: Si FFmpeg falla.
        """

        if use_parchment and parchment_path is None:
            raise MediaProcessError(
                "use_parchment=True requiere una ruta de pergamino válida"
            )

        required_inputs: list[Path] = [video_source, audio_path]
        if use_parchment and parchment_path is not None:
            required_inputs.append(parchment_path)
        for required in required_inputs:
            if not required.exists():
                raise MediaProcessError(f"Entrada inexistente para el clip: {required}")
        if duration <= 0:
            raise MediaProcessError("La duración del clip debe ser positiva")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        command: list[str] = [
            self.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
        ]

        filters: list[str] = []
        if use_parchment:
            assert parchment_path is not None
            command.extend(
                [
                    "-loop",
                    "1",
                    "-framerate",
                    "30",
                    "-i",
                    str(parchment_path),
                ]
            )
            video_index = 1
            audio_index = 2
            filters.extend(
                [
                    (
                        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                        f"crop={width}:{height},setsar=1,format=rgb24[paper]"
                    ),
                    (
                        f"[{video_index}:v]scale={width}:{height}:"
                        "force_original_aspect_ratio=decrease,"
                        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=white,"
                        "setsar=1,format=rgb24[ink]"
                    ),
                    "[paper][ink]blend=all_mode=multiply:all_opacity=1[base]",
                ]
            )
        else:
            video_index = 0
            audio_index = 1
            filters.append(
                f"[{video_index}:v]scale={width}:{height}:"
                "force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1,format=rgb24[base]"
            )

        command.extend(["-i", str(video_source), "-i", str(audio_path)])
        next_input_index = audio_index + 1
        seal_index: int | None = None
        if seal_path is not None and seal_path.exists():
            seal_index = next_input_index
            command.extend(["-i", str(seal_path)])

        current = "base"
        if seal_index is not None:
            seal_size = 150 if width < height else 170
            margin = 42 if width < height else 48
            filters.append(
                f"[{seal_index}:v]scale={seal_size}:-1:force_original_aspect_ratio=decrease,"
                "format=rgba,colorchannelmixer=aa=0.35[seal]"
            )
            filters.append(
                f"[{current}][seal]overlay=W-w-{margin}:H-h-{margin}:format=auto[withseal]"
            )
            current = "withseal"

        if burn_subtitles and subtitles_path is not None and subtitles_path.exists():
            escaped = escape_filter_path(subtitles_path)
            font_size = 12 if width < height else 20
            margin_v = 28 if width < height else 22
            style = (
                "FontName=DejaVu Sans,"
                f"FontSize={font_size},"
                "PrimaryColour=&H00FFFFFF,"
                "OutlineColour=&H00000000,"
                "BackColour=&H80000000,"
                "BorderStyle=1,"
                "Outline=2,"
                "Shadow=1,"
                "Alignment=2,"
                f"MarginV={margin_v}"
            )
            filters.append(
                f"[{current}]subtitles='{escaped}':"
                f"fontsdir='{self.fonts_dir}':force_style='{style}'[subtitled]"
            )
            current = "subtitled"

        fade_out_start = max(0.0, duration - 0.25)
        fade_color = PARCHMENT_COLOR if use_parchment else "0xFFFFFF"
        filters.append(
            f"[{current}]fade=t=in:st=0:d=0.25:color={fade_color},"
            f"fade=t=out:st={fade_out_start:.3f}:d=0.25:color={fade_color},"
            "format=yuv420p[vout]"
        )
        filters.append(f"[{audio_index}:a]{VOICE_FILTER},apad[aout]")

        command.extend(
            [
                "-filter_complex",
                ";".join(filters),
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-t",
                f"{duration:.3f}",
                "-r",
                "30",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "21",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
        )
        try:
            await run_command(command, timeout=self.timeout)
        except MediaProcessError:
            logger.exception("Fallo al construir el clip %s", output_path.name)
            raise
        if not output_path.exists() or output_path.stat().st_size == 0:
            raise MediaProcessError(f"FFmpeg no generó el clip {output_path.name}")
        return output_path

    async def concat(self, clips: Sequence[Path], output_path: Path) -> Path:
        """Concatena clips idénticos con ``-c copy``.

        Args:
            clips: Lista ordenada de clips.
            output_path: MP4 final de la concatenación.

        Returns:
            Ruta escrita.
        """

        if not clips:
            raise MediaProcessError("No hay clips para concatenar")
        for clip in clips:
            if not clip.exists() or clip.stat().st_size == 0:
                raise MediaProcessError(f"Clip inválido: {clip}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        list_path = output_path.with_suffix(".concat.txt")
        lines = []
        for clip in clips:
            escaped = clip.resolve().as_posix().replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
        list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            await run_command(
                [
                    self.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(list_path),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(output_path),
                ],
                timeout=self.timeout,
            )
        finally:
            list_path.unlink(missing_ok=True)
        if not output_path.exists() or output_path.stat().st_size == 0:
            raise MediaProcessError("La concatenación produjo un archivo vacío")
        return output_path

    async def mix_music(
        self,
        video_path: Path,
        music_path: Path | None,
        output_path: Path,
        *,
        volume: float | None = None,
        fade_out: float = 3.0,
    ) -> Path:
        """Mezcla música en bucle al volumen configurado.

        Args:
            video_path: Vídeo concatenado con voz.
            music_path: Pista musical opcional.
            output_path: MP4 final.
            volume: Volumen relativo (por defecto ``self.music_volume``).
            fade_out: Segundos de desvanecimiento final.

        Returns:
            Ruta del vídeo final.
        """

        output_path.parent.mkdir(parents=True, exist_ok=True)
        if music_path is None or not music_path.exists():
            shutil.copy2(video_path, output_path)
            return output_path
        level = self.music_volume if volume is None else max(0.0, min(1.0, volume))
        if level <= 0:
            shutil.copy2(video_path, output_path)
            return output_path
        duration = await self.probe_duration(video_path)
        fade_start = max(0.0, duration - fade_out)
        filter_complex = (
            f"[1:a]volume={level:.3f},afade=t=out:st={fade_start:.3f}:d={fade_out:.3f}[bg];"
            "[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2:"
            "normalize=0[aout]"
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
                    str(video_path),
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(music_path),
                    "-filter_complex",
                    filter_complex,
                    "-map",
                    "0:v",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-ar",
                    "44100",
                    "-ac",
                    "2",
                    "-t",
                    f"{duration:.3f}",
                    "-movflags",
                    "+faststart",
                    str(output_path),
                ],
                timeout=self.timeout,
            )
        except MediaProcessError:
            logger.exception("Fallo al mezclar música en %s", video_path.name)
            raise
        if not output_path.exists() or output_path.stat().st_size == 0:
            raise MediaProcessError("La mezcla de música produjo un archivo vacío")
        return output_path

    async def create_silent_clip(
        self,
        video_source: Path,
        output_path: Path,
        duration: float,
        *,
        width: int = 1920,
        height: int = 1080,
    ) -> Path:
        """Crea un MP4 sin audio (usado para tarjetas de cierre)."""

        output_path.parent.mkdir(parents=True, exist_ok=True)
        filters = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=white,"
            "setsar=1,fps=30,format=yuv420p"
        )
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
                str(video_source),
                "-t",
                f"{duration:.3f}",
                "-vf",
                filters,
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "21",
                "-r",
                "30",
                "-pix_fmt",
                "yuv420p",
                str(output_path),
            ],
            timeout=self.timeout,
        )
        return output_path
