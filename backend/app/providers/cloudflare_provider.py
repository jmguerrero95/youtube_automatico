"""Proveedor de imágenes Cloudflare Workers AI (FLUX.1 Schnell)."""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
from collections.abc import Callable
from typing import Any

import httpx

from ..config import neurons_for_steps
from .base import (
    ImageProviderError,
    ProviderQuotaError,
    ProviderUnavailableError,
    ImageProvider,
)

logger = logging.getLogger(__name__)

CLOUDFLARE_API = "https://api.cloudflare.com/client/v4"
FLUX_MODEL = "@cf/black-forest-labs/flux-1-schnell"
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class CloudflareImageProvider(ImageProvider):
    """Cliente de FLUX.1 Schnell con reintentos y control de cuota."""

    name = "cloudflare"

    def __init__(
        self,
        account_id: str,
        api_token: str,
        *,
        steps: int = 4,
        neuron_cost: int | None = None,
        max_retries: int = 3,
        retry_base_delay: float = 1.0,
        timeout: float = 120.0,
        client: httpx.AsyncClient | None = None,
        on_image_generated: Callable[[], None] | None = None,
    ) -> None:
        """Configura el proveedor.

        Args:
            account_id: Account ID de Cloudflare.
            api_token: Token con permiso Workers AI.
            steps: Pasos de inferencia (4 = ~173 neuronas reales).
            neuron_cost: Coste explícito por imagen. Si se omite, se deriva de
                ``steps`` con la fórmula real de FLUX.1 Schnell.
            max_retries: Intentos totales.
            retry_base_delay: Base de backoff exponencial.
            timeout: Timeout HTTP.
            client: Cliente httpx inyectable para pruebas.
            on_image_generated: Callback ejecutado tras una imagen válida.
        """

        self.account_id = account_id.strip()
        self.api_token = api_token.strip()
        self.steps = steps
        self.neuron_cost = (
            neurons_for_steps(steps) if neuron_cost is None else neuron_cost
        )
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.timeout = timeout
        self._client = client
        self._owns_client = client is None
        self.on_image_generated = on_image_generated

    @property
    def model(self) -> str:
        """Nombre del modelo FLUX para Cloudflare."""

        return FLUX_MODEL

    def _endpoint(self) -> str:
        """Construye el endpoint de inferencia."""

        return f"{CLOUDFLARE_API}/accounts/{self.account_id}/ai/run/{FLUX_MODEL}"

    def _get_client(self) -> httpx.AsyncClient:
        """Devuelve el cliente HTTP, creándolo si es necesario."""

        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    def _validate_config(self) -> None:
        """Verifica credenciales presentes."""

        if not self.account_id or not self.api_token:
            raise ProviderUnavailableError(
                "Cloudflare requiere CF_ACCOUNT_ID y CF_API_TOKEN."
            )

    @staticmethod
    def _is_nsfw_rejection(status_code: int, detail: str) -> bool:
        """Detecta un falso positivo NSFW en la respuesta de Cloudflare."""

        return status_code == 400 and "nsfw" in detail.lower()

    async def generate(self, prompt: str) -> bytes:
        """Genera una imagen FLUX.1 Schnell.

        Si Cloudflare rechaza el prompt con HTTP 400/NSFW (falso positivo
        frecuente con escenas religiosas o textos en español), no se reintenta
        con un prompt genérico: se devuelve un error claro para que el usuario
        ajuste esa escena concreta sin gastar cuota en una imagen sin relación.

        Args:
            prompt: Prompt visual completo.

        Returns:
            Bytes de la imagen.

        Raises:
            ProviderUnavailableError: Si faltan credenciales.
            ProviderQuotaError: Si Cloudflare responde 429 tras reintentos.
            ImageProviderError: Ante respuestas inválidas, falsos positivos
                NSFW o errores persistentes.
        """

        self._validate_config()
        if not prompt.strip():
            raise ImageProviderError("El prompt de imagen está vacío")
        client = self._get_client()
        last_error = "error desconocido"
        attempt = 0
        while attempt < self.max_retries:
            attempt += 1
            try:
                response = await client.post(
                    self._endpoint(),
                    headers={
                        "Authorization": f"Bearer {self.api_token}",
                        "Content-Type": "application/json",
                    },
                    json={"prompt": prompt, "steps": self.steps},
                )
            except httpx.RequestError as exc:
                last_error = f"error de red: {exc}"
            else:
                if response.status_code == 200:
                    return self._decode_response(response)
                last_error = self._describe_error(response)
                if response.status_code == 429:
                    last_error = f"cuota agotada o rate limit: {last_error}"
                if self._is_nsfw_rejection(response.status_code, last_error):
                    logger.warning(
                        "Cloudflare bloqueó la escena por NSFW (posible falso "
                        "positivo); no se reintenta para no gastar cuota"
                    )
                    raise ImageProviderError(
                        "Cloudflare marcó la escena como NSFW (posible falso "
                        f"positivo): {last_error}. Ajusta el prompt de esta "
                        "escena; no se reintentó para no gastar cuota."
                    )
                if response.status_code not in RETRYABLE_STATUS:
                    raise ImageProviderError(
                        f"Cloudflare devolvió HTTP {response.status_code}: {last_error}"
                    )
            if attempt < self.max_retries:
                delay = self.retry_base_delay * (2 ** (attempt - 1))
                logger.warning(
                    "Cloudflare intento %s/%s falló (%s); esperando %.1fs",
                    attempt,
                    self.max_retries,
                    last_error,
                    delay,
                )
                await asyncio.sleep(delay)
        if "cuota" in last_error:
            raise ProviderQuotaError(f"Cloudflare sin cuota: {last_error}")
        raise ImageProviderError(
            f"Cloudflare falló tras {self.max_retries} intentos: {last_error}"
        )

    def _decode_response(self, response: httpx.Response) -> bytes:
        """Extrae y valida la imagen base64 de la respuesta."""

        try:
            payload = response.json()
            encoded = payload["result"]["image"]
            image_bytes = base64.b64decode(encoded, validate=True)
        except (ValueError, KeyError, TypeError, binascii.Error) as exc:
            raise ImageProviderError(
                "Respuesta de Cloudflare sin imagen base64 válida"
            ) from exc
        if not image_bytes:
            raise ImageProviderError("Cloudflare devolvió una imagen vacía")
        if self.on_image_generated is not None:
            self.on_image_generated()
        return image_bytes

    @staticmethod
    def _describe_error(response: httpx.Response) -> str:
        """Resume el cuerpo de error de Cloudflare sin exponer secretos."""

        try:
            payload = response.json()
            errors = payload.get("errors") or []
            if errors:
                return "; ".join(
                    str(item.get("message", item)) if isinstance(item, dict) else str(item)
                    for item in errors
                )
            return str(payload.get("message") or response.text[:240])
        except ValueError:
            return response.text[:240]

    async def test_connection(self) -> dict[str, Any]:
        """Valida el token contra el endpoint oficial ``tokens/verify``."""

        self._validate_config()
        client = self._get_client()
        try:
            response = await client.get(
                f"{CLOUDFLARE_API}/user/tokens/verify",
                headers={"Authorization": f"Bearer {self.api_token}"},
            )
        except httpx.RequestError as exc:
            raise ImageProviderError(f"No se pudo conectar con Cloudflare: {exc}") from exc
        if response.status_code != 200:
            raise ImageProviderError(
                f"Cloudflare rechazó el token (HTTP {response.status_code})"
            )
        payload = response.json()
        if not payload.get("success", False):
            raise ImageProviderError("Cloudflare no confirmó el token")
        return {
            "provider": self.name,
            "account_id_suffix": self.account_id[-4:],
            "model": self.model,
            "steps": self.steps,
            "neurons_per_image": self.neuron_cost,
        }

    async def aclose(self) -> None:
        """Cierra el cliente HTTP propio."""

        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None
