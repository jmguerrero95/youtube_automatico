"""Dependencias compartidas de la API."""

from __future__ import annotations

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..models import Project
from ..pipeline.orchestrator import Orchestrator
from ..services.queue_worker import QueueWorker


def get_orchestrator(request: Request) -> Orchestrator:
    """Obtiene el orquestador desde ``app.state``."""

    return request.app.state.orchestrator


def get_worker(request: Request) -> QueueWorker:
    """Obtiene el worker desde ``app.state``."""

    return request.app.state.worker


def load_project(
    db: Session, project_id: str, *, with_scenes: bool = True
) -> Project:
    """Carga un proyecto o responde 404.

    Args:
        db: Sesión SQLAlchemy.
        project_id: UUID.
        with_scenes: Precarga las escenas.

    Returns:
        Proyecto ORM.

    Raises:
        HTTPException: Si no existe.
    """

    statement = select(Project).where(Project.id == project_id)
    if with_scenes:
        statement = statement.options(selectinload(Project.scenes))
    project = db.scalar(statement)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Proyecto no encontrado",
        )
    return project
