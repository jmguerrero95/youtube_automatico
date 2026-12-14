"""Pruebas de los defaults y migraciones persistidas en SQLite."""

from __future__ import annotations

import pytest

from app.config import DEFAULT_VISUAL_STYLE
from app.database import SessionLocal, _migrate_legacy_neuron_defaults
from app.models import AppSettings


def test_default_visual_style_is_positive_and_clean() -> None:
    """El estilo global evita negaciones que FLUX puede interpretar mal."""

    lowered = DEFAULT_VISUAL_STYLE.lower()
    assert "no missing heads" not in lowered
    assert "no incomplete bodies" not in lowered
    assert "no random crowns" not in lowered
    assert "pure solid white background" not in lowered
    assert "clear heads and natural faces" in lowered
    assert lowered.endswith("no text, no watermark")


@pytest.mark.parametrize(
    "legacy_style",
    [
        "storybook scene with pure solid white background and simple shapes",
        "storybook art with people, no random crowns, no text",
    ],
)
def test_migration_replaces_risky_visual_style(legacy_style: str) -> None:
    """Los estilos antiguos con negaciones riesgosas se migran al nuevo."""

    with SessionLocal() as db:
        db.add(AppSettings(key="visual_style", value=legacy_style))
        db.commit()

    _migrate_legacy_neuron_defaults()

    with SessionLocal() as db:
        stored = db.get(AppSettings, "visual_style")
        assert stored is not None
        assert stored.value == DEFAULT_VISUAL_STYLE


def test_migration_keeps_unrelated_visual_style() -> None:
    """Un estilo personalizado sin frases riesgosas no se sobrescribe."""

    custom = "personal watercolor style with warm tones"
    with SessionLocal() as db:
        db.add(AppSettings(key="visual_style", value=custom))
        db.commit()

    _migrate_legacy_neuron_defaults()

    with SessionLocal() as db:
        stored = db.get(AppSettings, "visual_style")
        assert stored is not None
        assert stored.value == custom
