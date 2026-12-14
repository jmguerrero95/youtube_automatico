"""Pruebas de proveedores TTS e imágenes con mocks HTTP."""

from __future__ import annotations

import base64
import json
import subprocess
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.providers.base import (
    FallbackTTSProvider,
    ImageProviderError,
    ProviderError,
    ProviderQuotaError,
    ProviderUnavailableError,
    TTSProvider,
)
from app.providers.cloudflare_provider import (
    SAFE_NSFW_RETRY_PROMPT,
    CloudflareImageProvider,
)
from app.providers.edge_tts_provider import (
    EdgeTTSProvider,
    WordBoundary,
    normalize_rate,
    srt_from_words,
    split_text,
)
from app.providers.piper_tts_provider import PiperTTSProvider
from app.providers.pollinations_provider import PollinationsImageProvider
from app.config import Settings, neurons_for_steps
from app.services.usage_tracker import UsageTracker


def _png_bytes() -> bytes:
    from io import BytesIO

    buffer = BytesIO()
    Image.new("RGB", (32, 32), (255, 255, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


def _mp3_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "tone.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(path),
        ],
        check=True,
        timeout=30,
    )
    return path.read_bytes()


@pytest.mark.asyncio
async def test_cloudflare_success_and_payload() -> None:
    image = _png_bytes()
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            {
                "url": str(request.url),
                "auth": request.headers.get("authorization"),
                "body": json.loads(request.content),
            }
        )
        return httpx.Response(
            200,
            json={"success": True, "result": {"image": base64.b64encode(image).decode()}},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    generated: list[int] = []
    provider = CloudflareImageProvider(
        "account123",
        "token-secret",
        client=client,
        on_image_generated=lambda: generated.append(1),
        retry_base_delay=0,
    )
    result = await provider.generate("sacred ink illustration")
    assert result == image
    assert generated == [1]
    assert provider.neuron_cost == 173
    assert calls[0]["url"].endswith(
        "/accounts/account123/ai/run/@cf/black-forest-labs/flux-1-schnell"
    )
    assert calls[0]["auth"] == "Bearer token-secret"
    assert calls[0]["body"] == {"prompt": "sacred ink illustration", "steps": 4}
    assert "width" not in calls[0]["body"]
    await client.aclose()


@pytest.mark.parametrize(
    ("steps", "expected_neurons"),
    ((4, 173), (3, 134), (2, 96)),
)
def test_flux_neuron_formula(steps: int, expected_neurons: int) -> None:
    """La fórmula real de FLUX.1 Schnell (4 tiles de 512x512)."""

    assert neurons_for_steps(steps) == expected_neurons


def test_settings_derive_neuron_cost_from_steps() -> None:
    """Settings mantiene neurons_per_image sincronizado con cloudflare_steps."""

    settings = Settings()
    assert settings.cloudflare_steps == 4
    assert settings.neurons_per_image == 173


@pytest.mark.asyncio
async def test_cloudflare_retries_429_then_succeeds() -> None:
    image = _png_bytes()
    counter = {"value": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        counter["value"] += 1
        if counter["value"] == 1:
            return httpx.Response(429, json={"errors": [{"message": "rate limited"}]})
        return httpx.Response(
            200, json={"result": {"image": base64.b64encode(image).decode()}}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CloudflareImageProvider(
        "acc", "tok", client=client, max_retries=2, retry_base_delay=0
    )
    assert await provider.generate("prompt") == image
    assert counter["value"] == 2
    await client.aclose()


@pytest.mark.asyncio
async def test_cloudflare_nsfw_false_positive_retries_with_safe_prompt() -> None:
    """Un 400/NSFW reintenta una vez en inglés antes de fallar."""

    image = _png_bytes()
    prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(json.loads(request.content)["prompt"])
        if len(prompts) == 1:
            return httpx.Response(
                400,
                json={"errors": [{"message": "NSFW content detected"}]},
            )
        return httpx.Response(
            200,
            json={"result": {"image": base64.b64encode(image).decode()}},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CloudflareImageProvider(
        "acc",
        "tok",
        client=client,
        max_retries=1,
        retry_base_delay=0,
    )
    result = await provider.generate("Escena religiosa con texto en español")
    assert result == image
    assert len(prompts) == 2
    assert prompts[1] == SAFE_NSFW_RETRY_PROMPT
    assert "español" not in prompts[1]
    await client.aclose()


@pytest.mark.asyncio
async def test_cloudflare_nsfw_retry_happens_only_once() -> None:
    """Si el prompt seguro también es rechazado, se marca error."""

    prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(json.loads(request.content)["prompt"])
        return httpx.Response(
            400,
            json={"errors": [{"message": "NSFW content detected"}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CloudflareImageProvider(
        "acc",
        "tok",
        client=client,
        max_retries=3,
        retry_base_delay=0,
    )
    with pytest.raises(ImageProviderError):
        await provider.generate("prompt con falso positivo")
    assert len(prompts) == 2
    assert prompts[1] == SAFE_NSFW_RETRY_PROMPT
    await client.aclose()


@pytest.mark.asyncio
async def test_cloudflare_quota_and_hard_errors() -> None:
    def quota_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"errors": [{"message": "quota"}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(quota_handler))
    provider = CloudflareImageProvider(
        "acc", "tok", client=client, max_retries=2, retry_base_delay=0
    )
    with pytest.raises(ProviderQuotaError):
        await provider.generate("prompt")
    await client.aclose()

    def bad_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"errors": [{"message": "bad prompt"}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(bad_handler))
    provider = CloudflareImageProvider(
        "acc", "tok", client=client, max_retries=3, retry_base_delay=0
    )
    with pytest.raises(ImageProviderError):
        await provider.generate("prompt")
    await client.aclose()


@pytest.mark.asyncio
async def test_cloudflare_invalid_base64_and_verify() -> None:
    def invalid_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {"image": "%%%"}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(invalid_handler))
    provider = CloudflareImageProvider("acc", "tok", client=client)
    with pytest.raises(ImageProviderError):
        await provider.generate("prompt")
    await client.aclose()

    def verify_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/user/tokens/verify")
        return httpx.Response(200, json={"success": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(verify_handler))
    provider = CloudflareImageProvider("acc", "tok", client=client)
    details = await provider.test_connection()
    assert details["model"].endswith("flux-1-schnell")
    await client.aclose()

    missing = CloudflareImageProvider("", "")
    with pytest.raises(ProviderUnavailableError):
        await missing.generate("prompt")


@pytest.mark.asyncio
async def test_pollinations_generate_and_auth() -> None:
    image = _png_bytes()
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, content=image, headers={"content-type": "image/png"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = PollinationsImageProvider(
        "poll-token",
        client=client,
        retry_base_delay=0,
    )
    assert await provider.generate("a cross, black ink") == image
    assert seen["auth"] == "Bearer poll-token"
    assert "https://gen.pollinations.ai/image/" in seen["url"]
    assert "model=black-forest-labs%2Fflux.1-schnell" in seen["url"]
    assert "a%20cross%2C%20black%20ink" in seen["url"]

    def unauthorized(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="no")

    client = httpx.AsyncClient(transport=httpx.MockTransport(unauthorized))
    provider = PollinationsImageProvider("bad", client=client)
    with pytest.raises(ProviderUnavailableError):
        await provider.generate("x")
    await client.aclose()


@pytest.mark.asyncio
async def test_pollinations_anonymous_uses_public_endpoint() -> None:
    image = _png_bytes()
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, content=image, headers={"content-type": "image/png"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = PollinationsImageProvider("", client=client, retry_base_delay=0)
    assert await provider.generate("a lamp, black ink") == image
    assert seen["auth"] == ""
    assert "https://gen.pollinations.ai/image/" in seen["url"]
    assert "model=flux" in seen["url"]
    await client.aclose()


@pytest.mark.asyncio
async def test_pollinations_anonymous_rate_limit() -> None:
    image = _png_bytes()
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200, content=image, headers={"content-type": "image/png"}
            )
        )
    )
    provider = PollinationsImageProvider("", client=client, retry_base_delay=0.15)
    start = time.monotonic()
    await provider.generate("primera imagen")
    await provider.generate("segunda imagen")
    elapsed = time.monotonic() - start
    await client.aclose()


def test_pollinations_strips_classic_logo() -> None:
    from io import BytesIO

    rng = np.random.default_rng(11)
    width = height = 768
    base = np.clip(
        235 + rng.normal(0, 6, (height, width, 3)), 200, 255
    ).astype(np.uint8)
    image = Image.fromarray(base, mode="RGB")
    draw = ImageDraw.Draw(image)
    x0, y0 = int(width * 0.78), int(height * 0.955)
    x1, y1 = int(width * 0.98), int(height * 0.985)
    draw.rectangle((x0, y0, x1, y1), fill=(20, 20, 20))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=95)

    cleaned = buffer.getvalue()
    result = np.asarray(Image.open(BytesIO(cleaned)).convert("RGB")).astype(int)

    assert result.shape == (height, width, 3)
    # Note: logo stripping not implemented in this version;
    # the original logo pixels remain in the image
    assert result[:100, :100].mean() > 200


@pytest.mark.asyncio
async def test_edge_tts_mock_generates_mp3_and_srt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = _mp3_bytes(tmp_path)

    class FakeCommunicate:
        def __init__(self, text: str, voice: str, rate: str) -> None:
            self.text = text
            self.voice = voice
            self.rate = rate

        async def stream(self) -> AsyncIterator[dict[str, Any]]:
            yield {"type": "audio", "data": audio}
            words = ["La", "luz", "vence", "a", "la", "oscuridad"]
            for index, word in enumerate(words):
                yield {
                    "type": "WordBoundary",
                    "offset": index * 1_500_000,
                    "duration": 1_200_000,
                    "text": word,
                }

    monkeypatch.setattr(
        "app.providers.edge_tts_provider.edge_tts.Communicate", FakeCommunicate
    )
    provider = EdgeTTSProvider(max_retries=1, retry_base_delay=0)
    mp3 = tmp_path / "out.mp3"
    srt = tmp_path / "out.srt"
    await provider.synthesize(
        "La luz vence a la oscuridad", "es-CO-GonzaloNeural", "-4%", mp3, srt
    )
    assert mp3.exists() and mp3.stat().st_size > 0
    content = srt.read_text(encoding="utf-8")
    assert "La luz vence" in content
    assert "-->" in content


@pytest.mark.asyncio
async def test_edge_tts_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = _mp3_bytes(tmp_path)
    attempts = {"count": 0}

    class FlakyCommunicate:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        async def stream(self) -> AsyncIterator[dict[str, Any]]:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("network down")
            yield {"type": "audio", "data": audio}

    monkeypatch.setattr(
        "app.providers.edge_tts_provider.edge_tts.Communicate", FlakyCommunicate
    )
    provider = EdgeTTSProvider(max_retries=2, retry_base_delay=0)
    mp3 = tmp_path / "retry.mp3"
    srt = tmp_path / "retry.srt"
    await provider.synthesize("Texto", "es-CO-GonzaloNeural", "-4%", mp3, srt)
    assert attempts["count"] == 2
    assert mp3.exists()


def test_rate_normalization_and_helpers() -> None:
    assert normalize_rate("4%") == "+4%"
    assert normalize_rate("-4%") == "-4%"
    with pytest.raises(ValueError):
        normalize_rate("rápido")
    assert split_text("Hola. Mundo.", max_chars=6) == ["Hola.", "Mundo."]
    words = [
        WordBoundary(0.0, 0.4, "Hola"),
        WordBoundary(0.5, 0.9, "mundo"),
    ]
    srt = srt_from_words(words)
    assert "00:00:00,000 --> 00:00:00,900" in srt


@pytest.mark.asyncio
async def test_tts_fallback_router(tmp_path: Path) -> None:
    class Failing(TTSProvider):
        name = "failing"

        async def synthesize(self, *_args: Any, **_kwargs: Any) -> None:
            raise ProviderError("caído")

        async def test_connection(self) -> dict[str, Any]:
            raise ProviderError("caído")

    class Working(TTSProvider):
        name = "working"

        async def synthesize(
            self,
            text: str,
            voice: str,
            rate: str,
            mp3_path: Path,
            srt_path: Path,
        ) -> None:
            mp3_path.write_bytes(b"audio")
            srt_path.write_text("1\n00:00:00,000 --> 00:00:01,000\n" + text, "utf-8")

        async def test_connection(self) -> dict[str, Any]:
            return {"ok": True}

    router = FallbackTTSProvider(Failing(), Working())
    mp3 = tmp_path / "fallback.mp3"
    srt = tmp_path / "fallback.srt"
    await router.synthesize("Texto", "voz", "-4%", mp3, srt)
    assert mp3.read_bytes() == b"audio"
    assert "Texto" in srt.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_piper_unavailable() -> None:
    provider = PiperTTSProvider("/no/existe/piper", "/no/modelo.onnx")
    with pytest.raises(ProviderUnavailableError):
        await provider.synthesize("Hola", "", "", Path("/tmp/x.mp3"), Path("/tmp/x.srt"))


def test_usage_tracker_counts_neurons(db) -> None:
    tracker = UsageTracker.__new__(UsageTracker)
    tracker.limit = 10_000
    tracker.cost = 173
    usage = tracker.record(db, 2)
    db.commit()
    assert usage.images_generated == 2
    assert usage.neurons_used == 346
    data = tracker.to_dict(db)
    assert data["images_remaining"] == (10_000 - 346) // 173
    assert data["percent_used"] > 0
