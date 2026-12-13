"""Fixtures compartidas de la suite backend."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="cvs-tests-"))
os.environ["DATA_DIR"] = str(TEST_DATA_DIR)
os.environ["DATABASE_URL"] = f"sqlite:///{(TEST_DATA_DIR / 'studio.db').as_posix()}"
os.environ["WORKER_ENABLED"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["FFMPEG_BIN"] = "ffmpeg"
os.environ["FFPROBE_BIN"] = "ffprobe"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.database import SessionLocal, reset_database  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_state() -> Generator[None, None, None]:
    """Reinicia base de datos y archivos de proyecto antes de cada prueba."""

    settings = get_settings()
    reset_database()
    for folder in (settings.data_dir / "projects", settings.data_dir / "tmp"):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
    yield


@pytest.fixture
def db() -> Generator[Session, None, None]:
    """Sesión SQLAlchemy independiente."""

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    """Cliente HTTP con lifespan completo y worker deshabilitado."""

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def data_dir() -> Path:
    """Directorio persistente de pruebas."""

    return get_settings().data_dir
