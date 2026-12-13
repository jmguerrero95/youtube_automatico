"""Worker secuencial en segundo plano para lotes de proyectos."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ..models import Project, ProjectStatus
from ..pipeline.orchestrator import Orchestrator, PipelineBusyError
from .events import EventBus

logger = logging.getLogger(__name__)

PROCESSING_STATUSES = {
    ProjectStatus.GENERATING_AUDIO,
    ProjectStatus.GENERATING_IMAGES,
    ProjectStatus.RENDERING,
    ProjectStatus.QUEUED,
}

SCENE_PROGRESS_RE = re.compile(r"(\d+)\s*/\s*(\d+)")


class QueueWorker:
    """Procesa un único trabajo pesado a la vez en orden FIFO."""

    def __init__(
        self,
        orchestrator: Orchestrator,
        session_factory: sessionmaker[Session],
        events: EventBus,
        *,
        enabled: bool = True,
    ) -> None:
        """Inicializa el worker.

        Args:
            orchestrator: Ejecutor del pipeline.
            session_factory: Fábrica de sesiones.
            events: Bus de eventos.
            enabled: Permite desactivarlo en pruebas.
        """

        self.orchestrator = orchestrator
        self.session_factory = session_factory
        self.events = events
        self.enabled = enabled
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._queued_ids: set[str] = set()
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self.current_project_id: str | None = None
        self.state = "inactivo" if enabled else "deshabilitado"

    async def start(self) -> None:
        """Inicia el loop y recupera trabajos tras un reinicio."""

        if not self.enabled:
            self.state = "deshabilitado"
            return
        if self._task is not None and not self._task.done():
            return
        await self.recover()
        self._stop.clear()
        self._task = asyncio.create_task(self._loop(), name="studio-queue-worker")
        logger.info("Worker de cola iniciado")

    async def stop(self) -> None:
        """Detiene el worker de forma ordenada."""

        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        self.state = "detenido"
        logger.info("Worker de cola detenido")

    async def recover(self) -> None:
        """Reencola proyectos interrumpidos por un reinicio."""

        session = self.session_factory()
        try:
            projects = list(
                session.scalars(
                    select(Project).order_by(
                        Project.queue_position.asc(), Project.created_at.asc()
                    )
                ).all()
            )
            recovered = 0
            for project in projects:
                if project.status in {
                    ProjectStatus.GENERATING_AUDIO,
                    ProjectStatus.GENERATING_IMAGES,
                    ProjectStatus.RENDERING,
                }:
                    if project.is_paused:
                        project.status = ProjectStatus.PAUSED
                        project.current_stage = "Pausado"
                    else:
                        project.status = ProjectStatus.QUEUED
                        project.queue_position = time.time()
                        self._push(project.id)
                        recovered += 1
                    session.add(project)
                elif project.status == ProjectStatus.QUEUED and not project.is_paused:
                    self._push(project.id)
                    recovered += 1
            session.commit()
            if recovered:
                logger.info("Recuperados %s proyectos para la cola", recovered)
            await self.publish_status()
        finally:
            session.close()

    def _push(self, project_id: str) -> None:
        """Añade un proyecto a la cola evitando duplicados."""

        if project_id in self._queued_ids:
            return
        self._queued_ids.add(project_id)
        self._queue.put_nowait(project_id)

    async def enqueue(self, project_id: str) -> None:
        """Marca un proyecto como encolado y lo añade al FIFO.

        Args:
            project_id: UUID del proyecto.
        """

        session = self.session_factory()
        try:
            project = session.get(Project, project_id)
            if project is None:
                raise ValueError(f"Proyecto no encontrado: {project_id}")
            project.status = ProjectStatus.QUEUED
            project.is_paused = False
            project.cancel_requested = False
            project.error_message = None
            project.queue_position = time.time()
            project.current_stage = "En cola"
            session.add(project)
            session.commit()
            self._push(project.id)
            await self.events.log(project.id, "Proyecto encolado")
        finally:
            session.close()
        if self.enabled:
            if self._task is None or self._task.done():
                await self.start()
            self.state = "procesando" if self.current_project_id else "inactivo"
        await self.publish_status()

    async def enqueue_many(self, project_ids: list[str]) -> None:
        """Encola un lote respetando el orden recibido."""

        for project_id in project_ids:
            await self.enqueue(project_id)

    async def _loop(self) -> None:
        """Consume la cola secuencialmente."""

        while not self._stop.is_set():
            try:
                project_id = await asyncio.wait_for(self._queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            self._queued_ids.discard(project_id)
            session = self.session_factory()
            try:
                project = session.get(Project, project_id)
                if project is None:
                    continue
                if project.is_paused:
                    project.status = ProjectStatus.PAUSED
                    session.commit()
                    continue
                if project.status != ProjectStatus.QUEUED:
                    continue
            finally:
                session.close()
            self.current_project_id = project_id
            self.state = "procesando"
            await self.publish_status()
            try:
                await self.orchestrator.process(project_id)
            except PipelineBusyError as exc:
                await self.events.log(
                    project_id, f"Worker ocupado: {exc}", level="warning"
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Error procesando %s", project_id)
            finally:
                self.current_project_id = None
                self.state = "inactivo"
                await self.publish_status()

    def _queue_rows(self, session: Session) -> list[Project]:
        """Proyectos actualmente en cola ordenados por FIFO."""

        return list(
            session.scalars(
                select(Project)
                .where(Project.status == ProjectStatus.QUEUED)
                .order_by(Project.queue_position.asc(), Project.created_at.asc())
            ).all()
        )

    async def status(self) -> dict[str, Any]:
        """Devuelve el estado del worker para la API."""

        session = self.session_factory()
        try:
            queued = self._queue_rows(session)
            current = (
                session.get(Project, self.current_project_id)
                if self.current_project_id
                else None
            )
            scene_number: int | None = None
            total_scenes: int | None = None
            if current is not None:
                match = SCENE_PROGRESS_RE.search(current.current_stage or "")
                if match:
                    scene_number = int(match.group(1))
                    total_scenes = int(match.group(2))
            return {
                "worker_enabled": self.enabled,
                "worker_state": self.state,
                "active": self.current_project_id is not None,
                "current_project_id": current.id if current else None,
                "current_project_title": current.title if current else None,
                "current_scene": scene_number,
                "total_scenes": total_scenes,
                "queued": [
                    {
                        "project_id": project.id,
                        "title": project.title,
                        "status": project.status,
                        "queue_position": project.queue_position,
                    }
                    for project in queued
                ],
            }
        finally:
            session.close()

    async def publish_status(self) -> None:
        """Difunde el estado actual de la cola."""

        try:
            await self.events.queue_event(await self.status())
        except Exception:  # pragma: no cover
            logger.exception("No se pudo publicar el estado de la cola")
