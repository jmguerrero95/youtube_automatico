"""Gestión de rutas persistentes dentro de ``data``."""

from __future__ import annotations

import shutil
from pathlib import Path

from ..config import Settings


class Storage:
    """Centraliza todas las rutas del estudio."""

    def __init__(self, settings: Settings) -> None:
        """Inicializa el almacenamiento.

        Args:
            settings: Configuración con ``data_dir``.
        """

        self.settings = settings
        self.root = settings.data_dir
        self.projects_root = self.root / "projects"
        self.assets_root = self.root / "assets"
        self.tmp_root = self.root / "tmp"
        self.settings.ensure_directories()

    def project_dir(self, project_id: str) -> Path:
        """Devuelve (y crea) el directorio de un proyecto."""

        path = self.projects_root / project_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def ensure_project_layout(self, project_id: str) -> dict[str, Path]:
        """Crea las subcarpetas estándar de un proyecto.

        Args:
            project_id: UUID del proyecto.

        Returns:
            Mapa de nombres a rutas.
        """

        base = self.project_dir(project_id)
        layout = {
            "base": base,
            "audio": base / "audio",
            "images": base / "images",
            "animations": base / "animations",
            "clips": base / "clips",
            "short": base / "short",
            "deliverables": base / "deliverables",
            "tmp": base / "tmp",
        }
        for path in layout.values():
            path.mkdir(parents=True, exist_ok=True)
        return layout

    def scene_audio_path(self, project_id: str, index: int) -> Path:
        """Ruta del MP3 de una escena."""

        return self.ensure_project_layout(project_id)["audio"] / f"scene_{index:03d}.mp3"

    def scene_srt_path(self, project_id: str, index: int) -> Path:
        """Ruta del SRT de una escena."""

        return self.ensure_project_layout(project_id)["audio"] / f"scene_{index:03d}.srt"

    def scene_image_path(self, project_id: str, index: int, variant: str) -> Path:
        """Ruta de una imagen procesada (``clean_16x9`` / ``clean_9x16``)."""

        return (
            self.ensure_project_layout(project_id)["images"]
            / f"scene_{index:03d}_{variant}.png"
        )

    def scene_raw_image_path(self, project_id: str, index: int) -> Path:
        """Ruta de la imagen cruda generada por IA."""

        return (
            self.ensure_project_layout(project_id)["images"]
            / f"scene_{index:03d}_raw.png"
        )

    def quote_card_path(self, project_id: str, index: int, variant: str = "16x9") -> Path:
        """Ruta de una placa de cita."""

        return (
            self.ensure_project_layout(project_id)["images"]
            / f"scene_{index:03d}_quote_{variant}.png"
        )

    def scene_animation_path(self, project_id: str, index: int, short: bool) -> Path:
        """Ruta del clip animado 16:9 o 9:16."""

        folder = "short" if short else "animations"
        suffix = "9x16" if short else "16x9"
        return (
            self.ensure_project_layout(project_id)[folder]
            / f"scene_{index:03d}_{suffix}_anim.mp4"
        )

    def scene_clip_path(self, project_id: str, index: int, short: bool) -> Path:
        """Ruta del clip postproducido."""

        folder = "short" if short else "clips"
        suffix = "9x16" if short else "16x9"
        return (
            self.ensure_project_layout(project_id)[folder]
            / f"clip_{index:03d}_{suffix}.mp4"
        )

    def deliverable_path(self, project_id: str, filename: str) -> Path:
        """Ruta dentro de ``deliverables``."""

        return self.ensure_project_layout(project_id)["deliverables"] / filename

    def log_path(self, project_id: str) -> Path:
        """Ruta del log persistente del proyecto."""

        return self.project_dir(project_id) / "pipeline.log"

    def asset_dir(self, kind: str) -> Path:
        """Directorio de un tipo de activo."""

        path = self.assets_root / kind
        path.mkdir(parents=True, exist_ok=True)
        return path

    def delete_project(self, project_id: str) -> None:
        """Elimina todos los archivos de un proyecto."""

        path = self.projects_root / project_id
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)

    def cleanup_temporary(self, project_id: str) -> list[str]:
        """Elimina intermedios pesados conservando entregables.

        Args:
            project_id: UUID del proyecto.

        Returns:
            Lista de directorios eliminados.
        """

        layout = self.ensure_project_layout(project_id)
        removed: list[str] = []
        for key in ("animations", "clips", "short", "tmp"):
            path = layout[key]
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
                path.mkdir(parents=True, exist_ok=True)
                removed.append(key)
        for raw in layout["images"].glob("*_raw.*"):
            raw.unlink(missing_ok=True)
        for draw in layout["animations"].glob("*.draw.mp4"):
            draw.unlink(missing_ok=True)
        return removed
