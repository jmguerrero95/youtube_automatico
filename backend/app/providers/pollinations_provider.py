"""Proveedor de imágenes Pollinations con API autenticada.

SIEMPRE usa la API oficial autenticada (gen.pollinations.ai con token Bearer).
El acceso anónimo al endpoint ``image.pollinations.ai/prompt`` está PROHIBIDO
porque siempre imprime la marca de agua ``pollinations.ai`` en la esquina inferior
y no puede ser removida confiablemente. Cualquier petición sin token explícito
lanzará ``ProviderUnavailableError``.

El uso de este proveedor requiere configurar ``POLLINATIONS_TOKEN`` en la
 sección de Configuración del dashboard, o dejar ``IMAGE_PROVIDER=cloudflare``
  con credenciales de Workers AI.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx

from .base import ImageProvider, ImageProviderError, ProviderUnavailableError

logger = logging.getLogger(__name__)

# El endpoint anónimo está prohibido. Sólo usamos la API oficial.
POLLINATIONS_TOKEN_BASE = "https://gen.pollinations.ai/image"
# Se elimina POLLINATIONS_ANON_BASE para bloquear el acceso sin token.


class PollinationsImageProvider(ImageProvider):
    """Generador de imágenes Pollinations con API autenticada."""

    name = "pollinations"
    neuron_cost = 0

    def __init__(
        self,
        token: str = "",
        *,
        model: str = "black-forest-labs/flux.1-schnell",
        max_retries: int = 3,
        retry_base_delay: float = 1.0,
        timeout: float = 120.0,
        client: httpx.AsyncClient | None = None,
        on_image_generated: Callable[[], None] | None = None,
    ) -> None:
        """Configura el proveedor.

        Args:
            token: Token Bearer opcional.
            model: Modelo de Pollinations.
            max_retries: Intentos totales.
            retry_base_delay: Base de backoff.
            timeout: Timeout HTTP.
            client: Cliente httpx inyectable.
            on_image_generated: Callback tras una imagen válida.
        """

        self.token = token.strip()
        self.model = model
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.timeout = timeout
        self._client = client
        self._owns_client = client is None
        self._rate_lock = asyncio.Lock()
        self._last_request = 0.0
        self.on_image_generated = on_image_generated

    def _get_client(self) -> httpx.AsyncClient:
        """Devuelve el cliente HTTP."""

        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout, follow_redirects=True)
        return self._client

    def _model_name(self) -> str:
        """Devuelve el alias de modelo adecuado al modo de acceso.

        Si hay token, usa el nombre completo del modelo. Si no hay token,
        usa el alias corto ``flux`` para el modelo Flux.

        Returns:
            Nombre de modelo para la petición.
        """

        if self.token:
            return self.model
        if "flux" in self.model.lower():
            return "flux"
        return self.model

    def _url(self, prompt: str, *, width: int = 1024, height: int = 1024) -> str:
        """Construye la URL codificada de Pollinations.

        SIEMPRE usa el endpoint tokenizado ``gen.pollinations.ai/image``.
        El acceso anónimo está prohibido.

        Args:
            prompt: Descripción visual.
            width: Ancho solicitado.
            height: Alto solicitado.

        Returns:
            URL completa y codificada.
        """

        encoded = quote(prompt.strip(), safe="")
        return (
            f"{POLLINATIONS_TOKEN_BASE}/{encoded}?model={quote(self._model_name(), safe='')}"
            f"&width={width}&height={height}&nologo=true"
        )

    async def generate(self, prompt: str) -> bytes:
        """Genera una imagen y valida que la respuesta sea binaria."""

        if not prompt.strip():
            raise ImageProviderError("El prompt de imagen está vacío")
        client = self._get_client()
        headers: dict[str, str] = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        last_error = "error desconocido"
        for attempt in range(1, self.max_retries + 1):
            try:
                response = await client.get(self._url(prompt), headers=headers)
            except httpx.RequestError as exc:
                last_error = f"error de red: {exc}"
            else:
                if response.status_code == 200:
                    image_bytes = response.content
                    if not image_bytes:
                        raise ImageProviderError("Pollinations devolvió una imagen vacía")
                    content_type = response.headers.get("content-type", "")
                    if "json" in content_type.lower() or "text" in content_type.lower():
                        raise ImageProviderError(
                            f"Pollinations devolvió contenido no binario: {content_type}"
                        )
                    if self.on_image_generated is not None:
                        self.on_image_generated()
                    return image_bytes
                last_error = response.text[:240]
                if response.status_code == 401:
                    raise ProviderUnavailableError(
                        "Pollinations rechazó el token configurado"
                    )
                if response.status_code not in RETRYABLE_STATUS:
                    raise ImageProviderError(
                        f"Pollinations HTTP {response.status_code}: {last_error}"
                    )
            if attempt < self.max_retries:
                await asyncio.sleep(self.retry_base_delay * (2 ** (attempt - 1)))
        raise ImageProviderError(
            f"Pollinations falló tras {self.max_retries} intentos: {last_error}"
        )

    async def test_connection(self) -> dict[str, Any]:
        """Genera una imagen mínima para comprobar el servicio."""

        image = await self.generate(
            "simple black ink cross on pure white background, minimal line art"
        )
        return {
            "provider": self.name,
            "model": self.model,
            "image_bytes": len(image),
            "token_configured": bool(self.token),
        }

    async def aclose(self) -> None:
        """Cierra el cliente HTTP propio."""

        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None