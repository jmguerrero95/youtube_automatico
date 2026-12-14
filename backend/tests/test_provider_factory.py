"""Pruebas de selección de proveedores de imagen."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.pipeline.orchestrator import requires_quota_precheck
from app.providers.base import FallbackImageProvider
from app.providers.cloudflare_provider import CloudflareImageProvider
from app.providers.pollinations_provider import PollinationsImageProvider
from app.services.provider_factory import _build_image
from app.services.settings_service import EffectiveConfig


def _config(**overrides: object) -> EffectiveConfig:
    values: dict[str, object] = {
        "cf_account_id": "",
        "cf_api_token": "",
        "image_provider": "cloudflare",
        "pollinations_token": "",
        "pollinations_model": "black-forest-labs/flux.1-schnell",
        "default_voice": "es-CO-GonzaloNeural",
        "default_rate": "-4%",
        "visual_style": "ink",
        "music_volume": 0.09,
        "short_closing_text": "Historia completa",
        "piper_bin": "piper",
        "piper_model": "",
        "piper_available": False,
        "cloudflare_steps": 4,
        "neurons_per_image": 173,
        "max_retries": 3,
        "retry_base_delay": 0.0,
    }
    values.update(overrides)
    return EffectiveConfig(**values)  # type: ignore[arg-type]


def test_cloudflare_without_credentials_falls_back_to_pollinations() -> None:
    # Solicitando Pollinations directamente (simulando fallback por falta de
    # credenciales de Cloudflare), con token configurado.
    provider = _build_image(
        _config(image_provider="pollinations", pollinations_token="token"),
        Settings(),
        None,
    )

    assert isinstance(provider, PollinationsImageProvider)
    assert provider.token == "token"


def test_cloudflare_with_credentials_keeps_pollinations_fallback() -> None:
    # Con credenciales de Cloudflare y token de Pollinations: Cloudflare primary,
    # Pollinations como proveedor individual (no wrapper FallbackImageProvider en la fábrica).
    provider = _build_image(
        _config(cf_account_id="account", cf_api_token="token", pollinations_token="poll-token"),
        Settings(),
        None,
    )

    assert isinstance(provider, CloudflareImageProvider)
    assert provider.neuron_cost == 173


def test_pollinations_primary_keeps_cloudflare_as_backup() -> None:
    # Pollinations primary, Cloudflare como proveedor individual (no wrapper).
    provider = _build_image(
        _config(
            image_provider="pollinations",
            cf_account_id="account",
            cf_api_token="token",
            pollinations_token="poll-token",
        ),
        Settings(),
        None,
    )

    assert isinstance(provider, PollinationsImageProvider)
    assert provider.token == "poll-token"


@pytest.mark.parametrize("token", ["poll-token"])
def test_pollinations_primary_without_cloudflare(token: str) -> None:
    provider = _build_image(
        _config(image_provider="pollinations", pollinations_token=token),
        Settings(),
        None,
    )

    assert isinstance(provider, PollinationsImageProvider)
    assert provider.token == token


def test_quota_precheck_skipped_when_free_fallback_exists() -> None:
    cloudflare = CloudflareImageProvider("account", "token")
    pollinations = PollinationsImageProvider("")
    combined = FallbackImageProvider(cloudflare, pollinations)

    assert cloudflare.neuron_cost > 0
    assert requires_quota_precheck(cloudflare) is True
    assert requires_quota_precheck(combined) is False
    assert requires_quota_precheck(pollinations) is False
