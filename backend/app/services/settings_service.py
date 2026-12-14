"""Configuración efectiva combinando entorno y base de datos."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, neurons_for_steps
from ..models import AppSettings

SETTING_KEYS = (
    "cf_account_id",
    "cf_api_token",
    "image_provider",
    "pollinations_token",
    "default_voice",
    "default_rate",
    "visual_style",
    "music_volume",
    "short_closing_text",
    "piper_bin",
    "piper_model",
)
SECRET_KEYS = {"cf_api_token", "pollinations_token"}


@dataclass
class EffectiveConfig:
    """Configuración lista para construir proveedores."""

    cf_account_id: str
    cf_api_token: str
    image_provider: str
    pollinations_token: str
    pollinations_model: str
    default_voice: str
    default_rate: str
    visual_style: str
    music_volume: float
    short_closing_text: str
    piper_bin: str
    piper_model: str
    piper_available: bool
    cloudflare_steps: int
    neurons_per_image: int
    max_retries: int
    retry_base_delay: float


def mask_secret(value: str | None) -> str | None:
    """Enmascara un secreto mostrando solo sus últimos cuatro caracteres.

    Args:
        value: Secreto original.

    Returns:
        Máscara segura o ``None``.
    """

    if not value:
        return None
    if len(value) <= 4:
        return "••••"
    return f"••••••••{value[-4:]}"


def load_effective_config(db: Session, settings: Settings) -> EffectiveConfig:
    """Combina variables de entorno y overrides de base de datos.

    Args:
        db: Sesión SQLAlchemy.
        settings: Configuración base.

    Returns:
        Configuración efectiva tipada.
    """

    rows = {
        row.key: row.value
        for row in db.scalars(select(AppSettings)).all()
    }

    def text_setting(key: str, default: str) -> str:
        value = rows.get(key)
        return value if value not in (None, "") else default

    def float_setting(key: str, default: float) -> float:
        value = rows.get(key)
        if value in (None, ""):
            return default
        try:
            return float(value)
        except ValueError:
            return default

    piper_bin = text_setting("piper_bin", settings.piper_bin)
    piper_model = text_setting("piper_model", settings.piper_model)
    piper_available = bool(
        piper_model
        and Path(piper_model).exists()
        and (shutil.which(piper_bin) or Path(piper_bin).exists())
    )
    provider = text_setting("image_provider", settings.image_provider).lower()
    if provider not in {"cloudflare", "pollinations"}:
        provider = "cloudflare"
    return EffectiveConfig(
        cf_account_id=text_setting("cf_account_id", settings.cf_account_id),
        cf_api_token=text_setting("cf_api_token", settings.cf_api_token),
        image_provider=provider,
        pollinations_token=text_setting(
            "pollinations_token", settings.pollinations_token
        ),
        pollinations_model=settings.pollinations_model,
        default_voice=text_setting("default_voice", settings.default_voice),
        default_rate=text_setting("default_rate", settings.default_rate),
        visual_style=text_setting("visual_style", settings.visual_style),
        music_volume=float_setting("music_volume", settings.music_volume),
        short_closing_text=text_setting(
            "short_closing_text", settings.short_closing_text
        ),
        piper_bin=piper_bin,
        piper_model=piper_model,
        piper_available=piper_available,
        cloudflare_steps=settings.cloudflare_steps,
        neurons_per_image=neurons_for_steps(settings.cloudflare_steps),
        max_retries=settings.max_retries,
        retry_base_delay=settings.retry_base_delay,
    )


def update_settings(
    db: Session,
    values: dict[str, str | float | None],
    *,
    clear_keys: set[str] | None = None,
) -> None:
    """Aplica overrides de configuración en la base de datos.

    Args:
        db: Sesión SQLAlchemy.
        values: Pares clave/valor a guardar.
        clear_keys: Claves que deben borrarse para volver al valor de entorno.
    """

    clear = clear_keys or set()
    for key in clear:
        row = db.get(AppSettings, key)
        if row is not None:
            db.delete(row)
    for key, value in values.items():
        if key not in SETTING_KEYS:
            continue
        if value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        row = db.get(AppSettings, key)
        if row is None:
            row = AppSettings(key=key, value=str(value))
            db.add(row)
        else:
            row.value = str(value)
    db.flush()


def safe_settings_dict(db: Session, settings: Settings) -> dict[str, object]:
    """Devuelve la configuración sin secretos para el frontend."""

    config = load_effective_config(db, settings)
    return {
        "cf_account_id": config.cf_account_id,
        "cf_api_token_masked": mask_secret(config.cf_api_token),
        "cf_api_token_configured": bool(config.cf_api_token),
        "image_provider": config.image_provider,
        "pollinations_token_masked": mask_secret(config.pollinations_token),
        "pollinations_token_configured": bool(config.pollinations_token),
        "default_voice": config.default_voice,
        "default_rate": config.default_rate,
        "visual_style": config.visual_style,
        "music_volume": config.music_volume,
        "short_closing_text": config.short_closing_text,
        "piper_bin": config.piper_bin,
        "piper_model": config.piper_model,
        "piper_available": config.piper_available,
    }
