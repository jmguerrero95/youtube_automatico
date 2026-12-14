"""Router de escenas: edición y regeneración individual."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Scene, SceneKind
from ..pipeline.orchestrator import (
    Orchestrator,
    PipelineBusyError,
    PipelineError,
)
from ..providers.base import ProviderQuotaError
from ..schemas import SceneOut, SceneRegenerateRequest, SceneUpdate
from .deps import get_orchestrator

router = APIRouter(prefix="/api/scenes", tags=["scenes"])


def _load_scene(db: Session, scene_id: int) -> Scene:
    """Carga una escena o lanza 404."""

    scene = db.get(Scene, scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="Escena no encontrada")
    return scene


@router.get("/{scene_id}", response_model=SceneOut)
def get_scene(scene_id: int, db: Session = Depends(get_db)) -> SceneOut:
    """Obtiene una escena por ID."""

    return SceneOut.from_scene(_load_scene(db, scene_id))


@router.patch("/{scene_id}", response_model=SceneOut)
async def update_scene(
    scene_id: int,
    payload: SceneUpdate,
    request: Request,
    db: Session = Depends(get_db),
    orchestrator: Orchestrator = Depends(get_orchestrator),
) -> SceneOut:
    """Edita prompt y/o texto de una escena."""

    _load_scene(db, scene_id)
    try:
        scene = await orchestrator.update_scene(
            scene_id, prompt=payload.prompt, text=payload.text
        )
    except PipelineBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SceneOut.from_scene(scene)


@router.post("/{scene_id}/regenerate", response_model=SceneOut)
async def regenerate_scene(
    scene_id: int,
    payload: SceneRegenerateRequest,
    request: Request,
    db: Session = Depends(get_db),
    orchestrator: Orchestrator = Depends(get_orchestrator),
) -> SceneOut:
    """Regenera únicamente la imagen de una escena."""

    _load_scene(db, scene_id)
    try:
        scene = await orchestrator.regenerate_scene(scene_id, payload.prompt)
    except PipelineBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ProviderQuotaError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SceneOut.from_scene(scene)


@router.get("/{scene_id}/image")
def scene_image(
    scene_id: int,
    variant: str = "16x9",
    db: Session = Depends(get_db),
) -> FileResponse:
    """Sirve la imagen limpia de una escena."""

    scene = _load_scene(db, scene_id)
    if scene.kind == SceneKind.QUOTE:
        value = scene.quote_image_path
        if variant == "9x16" and scene.image_9x16_path:
            value = scene.image_9x16_path
    else:
        value = (
            scene.image_9x16_path
            if variant == "9x16" and scene.image_9x16_path
            else scene.image_16x9_path
        )
    if not value or not Path(value).exists():
        raise HTTPException(status_code=404, detail="Imagen no disponible")
    return FileResponse(path=value, media_type="image/png")


@router.get("/{scene_id}/audio")
def scene_audio(
    scene_id: int,
    db: Session = Depends(get_db),
) -> FileResponse:
    """Sirve el MP3 de una escena."""

    scene = _load_scene(db, scene_id)
    if not scene.audio_path or not Path(scene.audio_path).exists():
        raise HTTPException(status_code=404, detail="Audio no disponible")
    return FileResponse(
        path=scene.audio_path,
        media_type="audio/mpeg",
        filename=f"scene_{scene.index:03d}.mp3",
    )
