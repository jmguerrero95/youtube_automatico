"""Router de estado del worker y la cola FIFO."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..schemas import QueueStatusOut
from ..services.queue_worker import QueueWorker
from .deps import get_worker

router = APIRouter(prefix="/api/queue", tags=["queue"])


@router.get("", response_model=QueueStatusOut)
async def queue_status(worker: QueueWorker = Depends(get_worker)) -> QueueStatusOut:
    """Devuelve el estado actual del worker y la cola.

    Args:
        worker: Worker inyectado por la aplicación.

    Returns:
        Estado serializable de la cola.
    """

    return QueueStatusOut.model_validate(await worker.status())
