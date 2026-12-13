"""Router de activos: música, pergamino y sello."""

from __future__ import annotations

import mimetypes
import uuid
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import Asset, AssetKind
from ..pipeline.image_processor import save_parchment
from ..schemas import AssetOut
from ..services.storage import Storage

router = APIRouter(prefix="/api/assets", tags=["assets"])

ALLOWED_EXTENSIONS = {
    AssetKind.MUSIC: {".mp3", ".wav", ".m4a", ".aac", ".ogg"},
    AssetKind.PARCHMENT: {".png", ".jpg", ".jpeg"},
    AssetKind.SEAL: {".png"},
}


@router.get("", response_model=list[AssetOut])
def list_assets(
    kind: AssetKind | None = None, db: Session = Depends(get_db)
) -> list[AssetOut]:
    """Lista activos, opcionalmente filtrados por tipo."""

    statement = select(Asset).order_by(Asset.created_at.desc())
    if kind is not None:
        statement = statement.where(Asset.kind == kind)
    return [AssetOut.from_asset(asset) for asset in db.scalars(statement).all()]


@router.post("", response_model=AssetOut, status_code=status.HTTP_201_CREATED)
async def upload_asset(
    request: Request,
    file: UploadFile = File(...),
    kind: AssetKind = Form(...),
    name: str = Form(""),
    db: Session = Depends(get_db),
) -> AssetOut:
    """Sube un activo validando extensión y tamaño."""

    settings = get_settings()
    storage: Storage = request.app.state.storage
    original = file.filename or "asset.bin"
    suffix = Path(original).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS[kind]:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS[kind]))
        raise HTTPException(
            status_code=400,
            detail=f"Extensión no permitida para {kind.value}: {allowed}",
        )
    limit = settings.max_upload_mb * 1024 * 1024
    destination = storage.asset_dir(kind.value) / f"{uuid.uuid4().hex}{suffix}"
    total = 0
    try:
        with destination.open("wb") as handle:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise HTTPException(
                        status_code=413,
                        detail=f"El archivo supera {settings.max_upload_mb} MB",
                    )
                handle.write(chunk)
    except HTTPException:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    if total == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="El archivo está vacío")
    mime = (
        file.content_type
        or mimetypes.guess_type(original)[0]
        or "application/octet-stream"
    )
    asset = Asset(
        kind=kind,
        name=(name.strip() or Path(original).stem)[:240],
        original_filename=original[:240],
        path=str(destination),
        mime_type=mime,
        size_bytes=total,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return AssetOut.from_asset(asset)


@router.delete("/{asset_id}")
def delete_asset(asset_id: str, db: Session = Depends(get_db)) -> dict[str, bool]:
    """Elimina un activo del disco y de la base de datos."""

    asset = db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Activo no encontrado")
    Path(asset.path).unlink(missing_ok=True)
    db.delete(asset)
    db.commit()
    return {"ok": True}


@router.post("/parchment/default", response_model=AssetOut)
def create_default_parchment(
    request: Request, db: Session = Depends(get_db)
) -> AssetOut:
    """Crea (o reutiliza) el pergamino cálido integrado."""

    settings = get_settings()
    storage: Storage = request.app.state.storage
    existing = db.scalar(
        select(Asset).where(Asset.name == "Pergamino cálido integrado")
    )
    if existing is not None and Path(existing.path).exists():
        return AssetOut.from_asset(existing)
    path = settings.default_parchment_path
    save_parchment(path)
    asset = Asset(
        kind=AssetKind.PARCHMENT,
        name="Pergamino cálido integrado",
        original_filename="default_parchment.png",
        path=str(path),
        mime_type="image/png",
        size_bytes=path.stat().st_size,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return AssetOut.from_asset(asset)


@router.get("/{asset_id}/file")
def asset_file(asset_id: str, db: Session = Depends(get_db)) -> FileResponse:
    """Sirve el archivo de un activo."""

    asset = db.get(Asset, asset_id)
    if asset is None or not Path(asset.path).exists():
        raise HTTPException(status_code=404, detail="Activo no encontrado")
    return FileResponse(
        path=asset.path,
        media_type=asset.mime_type,
        filename=asset.original_filename,
    )
