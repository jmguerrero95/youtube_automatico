"""Router de proyectos: CRUD, cola por lotes y entregables."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..database import get_db
from ..models import Project, ProjectStatus, utcnow
from ..pipeline.orchestrator import (
    Orchestrator,
    PipelineBusyError,
    PipelineError,
)
from ..pipeline.script_parser import parse_script
from ..schemas import (
    BatchQueueRequest,
    MessageOut,
    ProjectCreate,
    ProjectDetail,
    ProjectOut,
    ProjectSummary,
    ProjectUpdate,
    StartRequest,
    ValidateRequest,
    ValidationOut,
    build_deliverables,
)
from ..services.queue_worker import QueueWorker
from ..services.storage import Storage
from .deps import get_orchestrator, get_worker, load_project

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _parse_validation(script_text: str) -> ValidationOut:
    """Ejecuta el parser y adapta el resultado al esquema de la API."""

    settings = get_settings()
    parsed = parse_script(
        script_text,
        words_per_minute=settings.word_rate_per_minute,
        quote_duration=settings.quote_silent_duration,
        neurons_per_image=settings.neurons_per_image,
        minimum_duration=settings.minimum_video_seconds,
    )
    return ValidationOut.model_validate(parsed.to_validation_dict())


@router.post("/validate", response_model=ValidationOut)
def validate_script(payload: ValidateRequest) -> ValidationOut:
    """Valida un guion sin persistirlo."""

    return _parse_validation(payload.script_text)


@router.post("/batch/queue", response_model=list[ProjectSummary])
async def queue_batch(
    payload: BatchQueueRequest,
    db: Session = Depends(get_db),
    worker: QueueWorker = Depends(get_worker),
) -> list[ProjectSummary]:
    """Encola varios proyectos en modo lote."""

    projects = list(
        db.scalars(
            select(Project)
            .where(Project.id.in_(payload.project_ids))
            .options(selectinload(Project.scenes))
        ).all()
    )
    if len(projects) != len(set(payload.project_ids)):
        raise HTTPException(status_code=404, detail="Algún proyecto no existe")
    for project in projects:
        if not project.script_text.strip():
            raise HTTPException(
                status_code=400,
                detail=f"El proyecto {project.title!r} no tiene guion",
            )
    for project in projects:
        await worker.enqueue(project.id)
    refreshed = list(
        db.scalars(
            select(Project)
            .where(Project.id.in_(payload.project_ids))
            .options(selectinload(Project.scenes))
        ).all()
    )
    return [ProjectSummary.from_project(project) for project in refreshed]


@router.get("", response_model=list[ProjectSummary])
def list_projects(db: Session = Depends(get_db)) -> list[ProjectSummary]:
    """Lista todos los proyectos ordenados por actualización."""

    projects = list(
        db.scalars(
            select(Project)
            .options(selectinload(Project.scenes))
            .order_by(Project.updated_at.desc())
        ).all()
    )
    return [ProjectSummary.from_project(project) for project in projects]


@router.post("", response_model=ProjectDetail, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> ProjectDetail:
    """Crea un proyecto en estado borrador."""

    settings = get_settings()
    storage: Storage = request.app.state.storage
    project = Project(
        title=payload.title.strip(),
        script_text=payload.script_text,
        voice=payload.voice or settings.default_voice,
        voice_rate=payload.voice_rate or settings.default_rate,
        visual_style=payload.visual_style or "",
        persona=payload.persona,
        pause_for_review=payload.pause_for_review,
        generate_short=payload.generate_short,
        music_asset_id=payload.music_asset_id,
        parchment_asset_id=payload.parchment_asset_id,
        seal_asset_id=payload.seal_asset_id,
        current_stage="Borrador",
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    layout = storage.ensure_project_layout(project.id)
    project.log_path = str(storage.log_path(project.id))
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectDetail.from_project(project)


@router.get("/{project_id}", response_model=ProjectDetail)
def get_project(
    project_id: str, db: Session = Depends(get_db)
) -> ProjectDetail:
    """Obtiene el detalle de un proyecto con escenas y entregables."""

    project = load_project(db, project_id)
    return ProjectDetail.from_project(project)


@router.patch("/{project_id}", response_model=ProjectDetail)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
) -> ProjectDetail:
    """Actualiza la configuración del proyecto."""

    project = load_project(db, project_id)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(project, key, value)
    if "script_text" in data:
        project.review_approved = False
    if "title" in data and data["title"]:
        project.title = data["title"].strip()
    project.updated_at = utcnow()
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectDetail.from_project(project)


@router.delete("/{project_id}", response_model=MessageOut)
def delete_project(
    project_id: str,
    request: Request,
    db: Session = Depends(get_db),
    worker: QueueWorker = Depends(get_worker),
) -> MessageOut:
    """Elimina un proyecto y sus archivos."""

    project = load_project(db, project_id)
    if worker.current_project_id == project_id:
        raise HTTPException(status_code=409, detail="El proyecto se está procesando")
    storage: Storage = request.app.state.storage
    storage.delete_project(project_id)
    db.delete(project)
    db.commit()
    return MessageOut(message="Proyecto eliminado")


@router.post("/{project_id}/validate", response_model=ValidationOut)
def validate_project(
    project_id: str, db: Session = Depends(get_db)
) -> ValidationOut:
    """Valida el guion guardado de un proyecto."""

    project = load_project(db, project_id, with_scenes=False)
    return _parse_validation(project.script_text)


@router.post("/{project_id}/start", response_model=ProjectOut)
async def start_project(
    project_id: str,
    payload: StartRequest,
    db: Session = Depends(get_db),
    worker: QueueWorker = Depends(get_worker),
    orchestrator: Orchestrator = Depends(get_orchestrator),
) -> ProjectOut:
    """Encola el proyecto para generar medios y renderizar."""

    project = load_project(db, project_id)
    if not project.script_text.strip():
        raise HTTPException(status_code=400, detail="El guion está vacío")
    parsed = parse_script(project.script_text)
    if parsed.errors:
        raise HTTPException(status_code=400, detail="; ".join(parsed.errors))
    if orchestrator.busy:
        raise HTTPException(
            status_code=409,
            detail="El worker está ocupado con otro proyecto; use la cola por lotes",
        )
    if worker.current_project_id == project_id:
        raise HTTPException(status_code=409, detail="El proyecto ya se está procesando")
    if payload.force:
        project.review_approved = False
        project.progress = 0.0
    project.status = ProjectStatus.QUEUED
    project.is_paused = False
    project.cancel_requested = False
    project.error_message = None
    project.current_stage = "En cola"
    project.completed_at = None
    db.add(project)
    db.commit()
    await worker.enqueue(project.id)
    db.refresh(project)
    return ProjectOut.from_project(project)


@router.post("/{project_id}/pause", response_model=ProjectOut)
async def pause_project(
    project_id: str,
    db: Session = Depends(get_db),
    worker: QueueWorker = Depends(get_worker),
) -> ProjectOut:
    """Solicita una pausa en el siguiente punto seguro."""

    project = load_project(db, project_id)
    project.is_paused = True
    if project.status == ProjectStatus.QUEUED:
        project.status = ProjectStatus.PAUSED
        project.current_stage = "Pausado"
    db.add(project)
    db.commit()
    await worker.publish_status()
    db.refresh(project)
    return ProjectOut.from_project(project)


@router.post("/{project_id}/resume", response_model=ProjectOut)
async def resume_project(
    project_id: str,
    db: Session = Depends(get_db),
    worker: QueueWorker = Depends(get_worker),
) -> ProjectOut:
    """Reanuda un proyecto pausado desde la caché."""

    project = load_project(db, project_id)
    if project.status not in {ProjectStatus.PAUSED, ProjectStatus.ERROR}:
        raise HTTPException(
            status_code=409, detail="El proyecto no está pausado ni en error"
        )
    project.is_paused = False
    project.cancel_requested = False
    project.error_message = None
    project.status = ProjectStatus.QUEUED
    project.current_stage = "En cola"
    db.add(project)
    db.commit()
    await worker.enqueue(project.id)
    db.refresh(project)
    return ProjectOut.from_project(project)


@router.post("/{project_id}/cancel", response_model=ProjectOut)
async def cancel_project(
    project_id: str,
    db: Session = Depends(get_db),
    worker: QueueWorker = Depends(get_worker),
) -> ProjectOut:
    """Cancela un proyecto de forma segura."""

    project = load_project(db, project_id)
    project.cancel_requested = True
    project.is_paused = False
    if project.status in {
        ProjectStatus.QUEUED,
        ProjectStatus.PAUSED,
        ProjectStatus.DRAFT,
        ProjectStatus.AWAITING_REVIEW,
    }:
        project.status = ProjectStatus.CANCELLED
        project.current_stage = "Cancelado"
    db.add(project)
    db.commit()
    await worker.publish_status()
    db.refresh(project)
    return ProjectOut.from_project(project)


@router.post("/{project_id}/retry", response_model=ProjectOut)
async def retry_project(
    project_id: str,
    db: Session = Depends(get_db),
    worker: QueueWorker = Depends(get_worker),
    orchestrator: Orchestrator = Depends(get_orchestrator),
) -> ProjectOut:
    """Reintenta desde la caché conservando lo ya generado."""

    project = load_project(db, project_id)
    if orchestrator.busy and worker.current_project_id != project_id:
        raise HTTPException(status_code=409, detail="El worker está ocupado")
    project.status = ProjectStatus.QUEUED
    project.error_message = None
    project.cancel_requested = False
    project.is_paused = False
    project.current_stage = "En cola (reintento)"
    db.add(project)
    db.commit()
    await worker.enqueue(project.id)
    db.refresh(project)
    return ProjectOut.from_project(project)


@router.post("/{project_id}/approve", response_model=ProjectOut)
async def approve_project(
    project_id: str,
    db: Session = Depends(get_db),
    worker: QueueWorker = Depends(get_worker),
) -> ProjectOut:
    """Aprueba la revisión visual y lanza el render final."""

    project = load_project(db, project_id)
    if project.status not in {
        ProjectStatus.AWAITING_REVIEW,
        ProjectStatus.COMPLETED,
    }:
        raise HTTPException(
            status_code=409,
            detail="El proyecto no está esperando revisión visual",
        )
    project.review_approved = True
    project.status = ProjectStatus.QUEUED
    project.current_stage = "En cola (aprobado)"
    project.error_message = None
    project.cancel_requested = False
    db.add(project)
    db.commit()
    await worker.enqueue(project.id)
    db.refresh(project)
    return ProjectOut.from_project(project)


@router.get("/{project_id}/deliverables", response_model=list)
def project_deliverables(
    project_id: str, db: Session = Depends(get_db)
) -> list:
    """Lista los entregables disponibles."""

    project = load_project(db, project_id)
    return build_deliverables(project)


@router.get("/{project_id}/logs")
def project_logs(
    project_id: str,
    request: Request,
    limit: int = 300,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Devuelve las últimas líneas del log persistente."""

    load_project(db, project_id, with_scenes=False)
    storage: Storage = request.app.state.storage
    path = storage.log_path(project_id)
    lines = (
        path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
        if path.exists()
        else []
    )
    return {"project_id": project_id, "lines": lines}


@router.post("/{project_id}/cleanup", response_model=MessageOut)
async def cleanup_project(
    project_id: str,
    db: Session = Depends(get_db),
    orchestrator: Orchestrator = Depends(get_orchestrator),
) -> MessageOut:
    """Elimina intermedios pesados conservando los entregables."""

    load_project(db, project_id, with_scenes=False)
    try:
        removed = await orchestrator.cleanup_temporary(project_id)
    except PipelineBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return MessageOut(
        message=(
            "Archivos temporales eliminados: " + ", ".join(removed)
            if removed
            else "No había archivos temporales"
        )
    )


FILE_KEYS = {
    "video_final": ("final_video_path", "video_final.mp4", "video/mp4"),
    "short": ("short_video_path", "short_01.mp4", "video/mp4"),
    "subtitles": ("subtitles_path", "subtitulos.srt", "application/x-subrip"),
    "timestamps": ("timestamps_path", "timestamps.txt", "text/plain"),
    "contact_sheet": ("contact_sheet_path", "contact_sheet.jpg", "image/jpeg"),
}


@router.get("/{project_id}/file/{kind}")
def project_file(
    project_id: str,
    kind: str,
    db: Session = Depends(get_db),
) -> FileResponse:
    """Sirve un entregable con descarga segura."""

    project = load_project(db, project_id, with_scenes=False)
    if kind not in FILE_KEYS:
        raise HTTPException(status_code=404, detail="Entregable desconocido")
    attribute, filename, media_type = FILE_KEYS[kind]
    value = getattr(project, attribute)
    if not value or not Path(value).exists():
        raise HTTPException(status_code=404, detail="Entregable no disponible")
    return FileResponse(
        path=value,
        media_type=media_type,
        filename=filename,
    )
