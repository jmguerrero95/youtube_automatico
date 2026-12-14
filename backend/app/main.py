"""Entrypoint FastAPI de Católico Video Studio."""

from __future__ import annotations

import asyncio
import logging
import platform
import shutil
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from . import __version__
from .api import assets, projects, queue, scenes, settings as settings_api, ws
from .config import Settings, get_settings
from .database import SessionLocal, check_database, init_db
from .pipeline.orchestrator import Orchestrator
from .services.events import EventBus
from .services.queue_worker import QueueWorker
from .services.storage import Storage
from .services.usage_tracker import UsageTracker

logger = logging.getLogger(__name__)


def _configure_logging(settings: Settings) -> None:
    """Configura logging estructurado a stdout."""

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
    # Las URLs de Cloudflare contienen el Account ID. No registramos las
    # peticiones HTTP para evitar filtrar credenciales en los logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Inicializa base de datos, motores y worker."""

    settings = get_settings()
    _configure_logging(settings)
    init_db()
    storage = Storage(settings)
    events = EventBus(storage.log_path)
    usage = UsageTracker(settings)
    orchestrator = Orchestrator(
        SessionLocal,
        settings,
        events,
        storage,
        usage,
    )
    worker = QueueWorker(
        orchestrator,
        SessionLocal,
        events,
        enabled=settings.worker_enabled,
    )
    app.state.settings = settings
    app.state.storage = storage
    app.state.events = events
    app.state.usage = usage
    app.state.orchestrator = orchestrator
    app.state.worker = worker
    await orchestrator.ensure_default_parchment()
    if settings.worker_enabled:
        await worker.start()
    logger.info(
        "%s v%s iniciado en el puerto interno 8000",
        settings.app_name,
        settings.app_version,
    )
    try:
        yield
    finally:
        await worker.stop()
        logger.info("Aplicación detenida")


app = FastAPI(
    title="Católico Video Studio",
    version=__version__,
    description="Estudio automatizado de vídeo whiteboard sobre pergamino",
    lifespan=lifespan,
)

_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(projects.router)
app.include_router(scenes.router)
app.include_router(assets.router)
app.include_router(settings_api.router)
app.include_router(queue.router)
app.include_router(ws.router)


@app.get("/api/health")
async def health() -> JSONResponse:
    """Healthcheck con Python, FFmpeg, FFprobe y base de datos."""

    settings = get_settings()
    ffmpeg_ok = False
    ffprobe_ok = False
    ffmpeg_detail = ""
    ffprobe_detail = ""
    try:
        ffmpeg_path = shutil.which(settings.ffmpeg_bin)
        if ffmpeg_path:
            result = await asyncio.to_thread(
                subprocess.run,
                [settings.ffmpeg_bin, "-version"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            ffmpeg_ok = result.returncode == 0
            ffmpeg_detail = result.stdout.splitlines()[0] if result.stdout else ""
        else:
            ffmpeg_detail = "ffmpeg no encontrado en PATH"
    except Exception as exc:  # pragma: no cover
        ffmpeg_detail = str(exc)
    try:
        ffprobe_path = shutil.which(settings.ffprobe_bin)
        if ffprobe_path:
            result = await asyncio.to_thread(
                subprocess.run,
                [settings.ffprobe_bin, "-version"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            ffprobe_ok = result.returncode == 0
            ffprobe_detail = result.stdout.splitlines()[0] if result.stdout else ""
        else:
            ffprobe_detail = "ffprobe no encontrado en PATH"
    except Exception as exc:  # pragma: no cover
        ffprobe_detail = str(exc)
    db_ok = await asyncio.to_thread(check_database)
    data_writable = False
    probe_detail = ""
    try:
        probe = settings.data_dir / ".healthcheck"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        data_writable = True
    except OSError as exc:
        data_writable = False
        probe_detail = str(exc)
    healthy = all([ffmpeg_ok, ffprobe_ok, db_ok, data_writable])
    payload = {
        "status": "ok" if healthy else "degraded",
        "version": settings.app_version,
        "components": {
            "python": platform.python_version(),
            "ffmpeg": {"ok": ffmpeg_ok, "detail": ffmpeg_detail},
            "ffprobe": {"ok": ffprobe_ok, "detail": ffprobe_detail},
            "database": {"ok": db_ok, "url": settings.resolved_database_url},
            "data_writable": {"ok": data_writable, "detail": probe_detail},
            "animator": {
                "ok": True,
                "engine": "DrawingHandAnimator",
            },
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return JSONResponse(status_code=200 if healthy else 503, content=payload)


@app.get("/api")
def api_root() -> dict[str, str]:
    """Información básica de la API."""

    return {
        "name": "Católico Video Studio",
        "version": __version__,
        "docs": "/docs",
    }


def _frontend_dist() -> Path:
    """Ruta del build de React."""

    return get_settings().frontend_dist


@app.get("/{full_path:path}", include_in_schema=False)
async def spa_or_static(full_path: str):
    """Sirve el frontend compilado y las rutas SPA."""

    if full_path.startswith("api/") or full_path in {"api", "docs", "openapi.json"}:
        return JSONResponse(status_code=404, content={"detail": "No encontrado"})
    dist = _frontend_dist()
    candidate = (dist / full_path).resolve()
    if dist.exists() and candidate.is_file() and str(candidate).startswith(str(dist.resolve())):
        return FileResponse(candidate)
    index = dist / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse(
        status_code=200,
        content={
            "message": "Católico Video Studio API activa. El frontend no está compilado.",
            "hint": "Ejecute `npm run build` en frontend/ o use `docker compose up --build`.",
            "docs": "/docs",
            "health": "/api/health",
        },
    )
