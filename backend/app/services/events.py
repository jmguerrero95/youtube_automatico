"""Bus de eventos y logs en tiempo real."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class EventBus:
    """Difunde eventos a los WebSockets y persiste logs por proyecto."""

    def __init__(self, log_path_factory: Any, *, buffer_size: int = 400) -> None:
        """Inicializa el bus.

        Args:
            log_path_factory: Callable ``(project_id) -> Path``.
            buffer_size: Líneas de log mantenidas en memoria.
        """

        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._buffers: dict[str, deque[dict[str, Any]]] = defaultdict(
            lambda: deque(maxlen=buffer_size)
        )
        self._log_path_factory = log_path_factory

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Registra un suscriptor.

        Returns:
            Cola por la que recibirá los eventos.
        """

        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Elimina un suscriptor."""

        self._subscribers.discard(queue)

    async def publish(self, event: dict[str, Any]) -> None:
        """Publica un evento a todos los suscriptores.

        Si una cola está llena se descarta el evento más antiguo para no
        bloquear el pipeline.
        """

        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait(event)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    continue

    async def log(
        self,
        project_id: str,
        message: str,
        *,
        level: str = "info",
        scene: int | None = None,
    ) -> None:
        """Registra una línea de log y la difunde.

        Args:
            project_id: Proyecto asociado.
            message: Texto del log.
            level: ``info``, ``warning`` o ``error``.
            scene: Número de escena opcional.
        """

        timestamp = datetime.now(timezone.utc)
        entry = {
            "type": "log",
            "project_id": project_id,
            "level": level,
            "message": message,
            "scene": scene,
            "timestamp": timestamp.isoformat(),
        }
        self._buffers[project_id].append(entry)
        try:
            path = Path(self._log_path_factory(project_id))
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(
                    f"{timestamp.isoformat()} [{level.upper()}] {message}\n"
                )
        except Exception:  # pragma: no cover - el log nunca debe abortar el render
            logger.exception("No se pudo escribir el log del proyecto %s", project_id)
        await self.publish(entry)

    async def project_event(
        self,
        project_id: str,
        event_type: str = "project",
        **payload: Any,
    ) -> None:
        """Publica un evento de proyecto con datos arbitrarios."""

        await self.publish(
            {"type": event_type, "project_id": project_id, **payload}
        )

    async def usage_event(self, usage: dict[str, Any]) -> None:
        """Publica una actualización de cuota."""

        await self.publish({"type": "usage", "usage": usage})

    async def queue_event(self, status: dict[str, Any]) -> None:
        """Publica una actualización de la cola."""

        await self.publish({"type": "queue", "status": status})

    def buffered_logs(self, project_id: str) -> list[dict[str, Any]]:
        """Devuelve las últimas líneas de log en memoria."""

        return list(self._buffers.get(project_id, []))

    def read_log_file(self, project_id: str, limit: int = 500) -> list[str]:
        """Lee las últimas líneas del log persistente."""

        path = Path(self._log_path_factory(project_id))
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[-limit:]
