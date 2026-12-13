"""WebSocket de eventos, logs y estado en tiempo real."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..database import SessionLocal
from ..schemas import ProjectSummary
from ..services.queue_worker import QueueWorker
from ..services.usage_tracker import UsageTracker
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from ..models import Project

router = APIRouter(prefix="/api/ws", tags=["websocket"])


def _snapshot(worker: QueueWorker) -> dict[str, Any]:
    """Construye un snapshot inicial para un cliente WebSocket."""

    session = SessionLocal()
    try:
        from ..schemas import UsageOut

        usage = UsageOut.model_validate(
            UsageTracker(worker.orchestrator.settings).to_dict(session)
        ).model_dump(mode="json")
        projects = list(
            session.scalars(
                select(Project)
                .options(selectinload(Project.scenes))
                .order_by(Project.updated_at.desc())
            ).all()
        )
        return {
            "type": "snapshot",
            "usage": usage,
            "projects": [
                ProjectSummary.from_project(project).model_dump(mode="json")
                for project in projects
            ],
            "queue": None,
        }
    finally:
        session.close()


@router.websocket("/events")
async def events_socket(websocket: WebSocket, project_id: str | None = None) -> None:
    """Emite logs y cambios de estado en vivo.

    Args:
        websocket: Conexión WebSocket.
        project_id: Filtro opcional por proyecto.
    """

    await websocket.accept()
    worker: QueueWorker = websocket.app.state.worker
    events = websocket.app.state.events
    queue = events.subscribe()
    try:
        snapshot = _snapshot(worker)
        snapshot["queue"] = await worker.status()
        await websocket.send_json(snapshot)
        last_heartbeat = time.monotonic()
        while True:
            while not queue.empty():
                event = queue.get_nowait()
                if project_id and event.get("project_id") not in (None, project_id):
                    continue
                await websocket.send_json(event)
            try:
                message = await asyncio.wait_for(
                    websocket.receive_text(), timeout=0.4
                )
                if message.strip().lower() == "ping":
                    await websocket.send_json({"type": "pong"})
            except asyncio.TimeoutError:
                pass
            if time.monotonic() - last_heartbeat > 20:
                await websocket.send_json({"type": "heartbeat"})
                last_heartbeat = time.monotonic()
    except WebSocketDisconnect:
        pass
    except RuntimeError:
        pass
    finally:
        events.unsubscribe(queue)
