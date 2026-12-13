"""Configuración de SQLAlchemy para Católico Video Studio."""

from __future__ import annotations

import logging
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import event, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()
settings.ensure_directories()


class Base(DeclarativeBase):
    """Base declarativa de todos los modelos ORM."""


def _build_engine(url: str) -> Engine:
    """Crea el engine con opciones seguras para SQLite.

    Args:
        url: URL SQLAlchemy.

    Returns:
        Engine configurado.
    """

    connect_args: dict[str, Any] = {}
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False, "timeout": 30}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True, future=True)


engine = _build_engine(settings.resolved_database_url)
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
    class_=Session,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
    """Activa claves foráneas y WAL al abrir conexiones SQLite."""

    if engine.url.get_backend_name() != "sqlite":
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


def init_db() -> None:
    """Crea las tablas y los directorios persistentes."""

    from . import models  # noqa: F401  (registra los modelos en el metadata)

    settings.ensure_directories()
    Base.metadata.create_all(bind=engine)
    logger.info("Base de datos inicializada: %s", engine.url)


def get_db() -> Generator[Session, None, None]:
    """Dependencia de FastAPI que entrega una sesión por petición."""

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Context manager transaccional para workers y servicios."""

    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database() -> bool:
    """Comprueba que la base de datos responde a una consulta trivial.

    Returns:
        ``True`` si la consulta funciona.
    """

    from sqlalchemy import text

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:  # pragma: no cover - depende del entorno
        logger.exception("La base de datos no responde")
        return False


def reset_database() -> None:
    """Elimina y recrea todas las tablas (exclusivo para pruebas)."""

    from . import models  # noqa: F401

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
