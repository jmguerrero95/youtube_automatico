"""Router de configuración, voces y cuota diaria."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..providers.base import ProviderError
from ..providers.cloudflare_provider import CloudflareImageProvider
from ..providers.edge_tts_provider import EdgeTTSProvider
from ..providers.pollinations_provider import PollinationsImageProvider
from ..schemas import (
    SettingsOut,
    SettingsUpdate,
    TestConnectionOut,
    UsageOut,
    VoiceOption,
)
from ..services.settings_service import (
    load_effective_config,
    safe_settings_dict,
    update_settings,
)
from ..services.usage_tracker import UsageTracker

router = APIRouter(prefix="/api/settings", tags=["settings"])

VOICES: list[VoiceOption] = [
    VoiceOption(
        short_name="es-CO-GonzaloNeural",
        display_name="Gonzalo (Colombia)",
        gender="Male",
        locale="es-CO",
    ),
    VoiceOption(
        short_name="es-MX-JorgeNeural",
        display_name="Jorge (México)",
        gender="Male",
        locale="es-MX",
    ),
    VoiceOption(
        short_name="es-ES-AlvaroNeural",
        display_name="Álvaro (España)",
        gender="Male",
        locale="es-ES",
    ),
    VoiceOption(
        short_name="es-CO-SalomeNeural",
        display_name="Salomé (Colombia)",
        gender="Female",
        locale="es-CO",
    ),
    VoiceOption(
        short_name="es-ES-ElviraNeural",
        display_name="Elvira (España)",
        gender="Female",
        locale="es-ES",
    ),
    VoiceOption(
        short_name="es-MX-DaliaNeural",
        display_name="Dalia (México)",
        gender="Female",
        locale="es-MX",
    ),
    VoiceOption(
        short_name="es-AR-TomasNeural",
        display_name="Tomás (Argentina)",
        gender="Male",
        locale="es-AR",
    ),
]


@router.get("", response_model=SettingsOut)
def read_settings(db: Session = Depends(get_db)) -> SettingsOut:
    """Devuelve la configuración enmascarada."""

    settings = get_settings()
    return SettingsOut.model_validate(safe_settings_dict(db, settings))


@router.put("", response_model=SettingsOut)
def apply_settings(
    payload: SettingsUpdate, db: Session = Depends(get_db)
) -> SettingsOut:
    """Actualiza la configuración persistente."""

    settings = get_settings()
    values = payload.model_dump(
        exclude={
            "clear_cf_api_token",
            "clear_pollinations_token",
        },
        exclude_unset=True,
    )
    clear: set[str] = set()
    if payload.clear_cf_api_token:
        clear.add("cf_api_token")
        values.pop("cf_api_token", None)
    if payload.clear_pollinations_token:
        clear.add("pollinations_token")
        values.pop("pollinations_token", None)
    update_settings(db, values, clear_keys=clear)
    db.commit()
    return SettingsOut.model_validate(safe_settings_dict(db, settings))


@router.get("/voices", response_model=list[VoiceOption])
def list_voices() -> list[VoiceOption]:
    """Lista voces neuronales recomendadas en español."""

    return VOICES


@router.get("/usage", response_model=UsageOut)
def get_usage(db: Session = Depends(get_db)) -> UsageOut:
    """Devuelve el consumo de Cloudflare del día UTC."""

    settings = get_settings()
    tracker = UsageTracker(settings)
    return UsageOut.model_validate(tracker.to_dict(db))


@router.post("/test/cloudflare", response_model=TestConnectionOut)
async def test_cloudflare(db: Session = Depends(get_db)) -> TestConnectionOut:
    """Prueba las credenciales de Cloudflare."""

    settings = get_settings()
    config = load_effective_config(db, settings)
    provider = CloudflareImageProvider(
        config.cf_account_id,
        config.cf_api_token,
        steps=config.cloudflare_steps,
        neuron_cost=config.neurons_per_image,
        max_retries=1,
        retry_base_delay=0,
    )
    try:
        details = await provider.test_connection()
        return TestConnectionOut(
            ok=True, message="Conexión con Cloudflare verificada", details=details
        )
    except ProviderError as exc:
        return TestConnectionOut(ok=False, message=str(exc))
    finally:
        await provider.aclose()


@router.post("/test/pollinations", response_model=TestConnectionOut)
async def test_pollinations(db: Session = Depends(get_db)) -> TestConnectionOut:
    """Genera una imagen mínima con Pollinations."""

    settings = get_settings()
    config = load_effective_config(db, settings)
    provider = PollinationsImageProvider(
        config.pollinations_token,
        model=config.pollinations_model,
        max_retries=1,
        retry_base_delay=0,
    )
    try:
        details = await provider.test_connection()
        return TestConnectionOut(
            ok=True, message="Pollinations respondió correctamente", details=details
        )
    except ProviderError as exc:
        return TestConnectionOut(ok=False, message=str(exc))
    finally:
        await provider.aclose()


@router.post("/test/edge-tts", response_model=TestConnectionOut)
async def test_edge_tts(db: Session = Depends(get_db)) -> TestConnectionOut:
    """Sintetiza una frase de prueba con edge-tts."""

    settings = get_settings()
    config = load_effective_config(db, settings)
    provider = EdgeTTSProvider(
        ffmpeg_bin=settings.ffmpeg_bin,
        ffprobe_bin=settings.ffprobe_bin,
        max_retries=1,
        retry_base_delay=0,
    )
    try:
        details = await provider.test_connection()
        return TestConnectionOut(
            ok=True,
            message=f"edge-tts operativo con {config.default_voice}",
            details=details,
        )
    except ProviderError as exc:
        return TestConnectionOut(ok=False, message=str(exc))
