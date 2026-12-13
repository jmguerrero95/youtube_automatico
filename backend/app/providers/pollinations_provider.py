"""Proveedor de imágenes de respaldo Pollinations."""

from __future__ import annotations

import asyncio
import io
import logging
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx
import numpy as np
from PIL import Image, ImageFilter

from .base import ImageProvider, ImageProviderError, ProviderUnavailableError

logger = logging.getLogger(__name__)

POLLINATIONS_TOKEN_BASE = "https://gen.pollinations.ai/image"
POLLINATIONS_ANON_BASE = "https://image.pollinations.ai/prompt"
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
LOGO_BOX = (0.772, 0.948, 0.998, 0.992)


def strip_classic_logo(image_bytes: bytes) -> bytes:
    """Elimina el logotipo que la API Classic añade en la esquina inferior.

    El endpoint anónimo imprime siempre ``pollinations.ai`` sobre la imagen.
    Se sustituye esa franja por una textura tomada de la zona inmediatamente
    superior, corrigiendo el gradiente local para que la unión no se note.

    Args:
        image_bytes: Imagen original (JPEG/PNG/WebP).

    Returns:
        PNG sin el logotipo, o los bytes originales si no se pudo procesar.
    """

    try:
        source = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Exception:  # pragma: no cover - respuesta no decodificable
        return image_bytes
    width, height = source.size
    if width < 320 or height < 320:
        return image_bytes
    array = np.asarray(source).astype(np.float32)
    x0, x1 = int(width * LOGO_BOX[0]), int(width * LOGO_BOX[2])
    y0, y1 = int(height * LOGO_BOX[1]), int(height * LOGO_BOX[3])
    patch_height = y1 - y0
    width_px = x1 - x0
    if patch_height <= 4 or width_px <= 8:
        return image_bytes

    def smooth_row(row: np.ndarray) -> np.ndarray:
        kernel = 11
        padded = np.pad(row, ((kernel // 2, kernel // 2), (0, 0)), mode="edge")
        return np.stack(
            [padded[i : i + kernel].mean(axis=0) for i in range(row.shape[0])]
        )

    top = smooth_row(
        np.median(array[max(0, y0 - 5) : y0, x0:x1], axis=0)
    )
    bottom = smooth_row(
        np.median(array[min(height, y1 + 1) : min(height, y1 + 6), x0:x1], axis=0)
    )
    ramp = np.linspace(0.0, 1.0, patch_height, dtype=np.float32)[:, None, None]
    target = top[None, :, :] * (1.0 - ramp) + bottom[None, :, :] * ramp

    texture = array[y0 - patch_height : y0, x0:x1]
    low = np.asarray(
        Image.fromarray(np.clip(texture, 0, 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(4)
        )
    ).astype(np.float32)
    patch = texture - low + target

    alpha = np.ones((patch_height, width_px), dtype=np.float32)
    feather = 3
    for index in range(feather):
        value = (index + 1) / feather
        alpha[index, :] = np.minimum(alpha[index, :], value)
        alpha[-1 - index, :] = np.minimum(alpha[-1 - index, :], value)
        alpha[:, index] = np.minimum(alpha[:, index], value)
        alpha[:, -1 - index] = np.minimum(alpha[:, -1 - index], value)
    alpha = alpha[:, :, None]
    array[y0:y1, x0:x1] = array[y0:y1, x0:x1] * (1 - alpha) + patch * alpha

    result = Image.fromarray(np.clip(array, 0, 255).astype(np.uint8))
    output = io.BytesIO()
    result.save(output, format="PNG", optimize=True)
    return output.getvalue()


class PollinationsImageProvider(ImageProvider):
    """Generador de imágenes gratuito con fallback opcional."""

    name = "pollinations"
    neuron_cost = 0
    ANON_MIN_INTERVAL = 45.0

    def __init__(
        self,
        token: str = "",
        *,
        model: str = "black-forest-labs/flux.1-schnell",
        max_retries: int = 3,
        retry_base_delay: float = 1.0,
        timeout: float = 120.0,
        anon_min_interval: float = ANON_MIN_INTERVAL,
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
            anon_min_interval: Separación mínima entre peticiones anónimas.
            client: Cliente httpx inyectable.
            on_image_generated: Callback tras una imagen válida.
        """

        self.token = token.strip()
        self.model = model
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.timeout = timeout
        self.anon_min_interval = anon_min_interval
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

        El endpoint anónimo usa alias cortos (`flux`), mientras que la API con
        token acepta el identificador completo del modelo.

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

        Sin token se usa el endpoint público heredado, que permite generar
        imágenes anónimas con límite de una petición cada 45 segundos. Con
        token se usa la API oficial autenticada.

        Args:
            prompt: Descripción visual.
            width: Ancho solicitado.
            height: Alto solicitado.

        Returns:
            URL completa y codificada.
        """

        encoded = quote(prompt.strip(), safe="")
        base = POLLINATIONS_TOKEN_BASE if self.token else POLLINATIONS_ANON_BASE
        return (
            f"{base}/{encoded}?model={quote(self._model_name(), safe='')}"
            f"&width={width}&height={height}&nologo=true"
        )

    async def _wait_for_slot(self) -> None:
        """Respeta el intervalo del endpoint anónimo.

        El acceso sin token limita a una imagen cada 45 segundos por IP. Se
        serializan las peticiones de esta instancia para no provocar errores
        402 evitables.
        """

        if self.token:
            return
        async with self._rate_lock:
            now = time.monotonic()
            delay = self.anon_min_interval - (now - self._last_request)
            if delay > 0:
                logger.info(
                    "Pollinations anónimo: esperando %.0f s para respetar el límite",
                    delay,
                )
                await asyncio.sleep(delay)
            self._last_request = time.monotonic()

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
            await self._wait_for_slot()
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
                    if not self.token:
                        image_bytes = await asyncio.to_thread(
                            strip_classic_logo, image_bytes
                        )
                    if self.on_image_generated is not None:
                        self.on_image_generated()
                    return image_bytes
                last_error = response.text[:240]
                if response.status_code == 401:
                    raise ProviderUnavailableError(
                        "Pollinations rechazó el token configurado"
                    )
                if response.status_code == 402 and not self.token:
                    # Otra petición de la misma IP pudo consumir el turno.
                    if attempt < self.max_retries:
                        logger.warning(
                            "Pollinations anónimo sin cupo; reintentando en %.0f s",
                            self.anon_min_interval,
                        )
                        await asyncio.sleep(self.anon_min_interval)
                        continue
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
