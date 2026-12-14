"""Configuración de SQLAlchemy para Católico Video Studio."""

from __future__ import annotations

import logging
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import event, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import DEFAULT_VISUAL_STYLE, get_settings, neurons_for_steps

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
    _migrate_legacy_neuron_defaults()
    logger.info("Base de datos inicializada: %s", engine.url)


def _migrate_legacy_neuron_defaults() -> None:
    """Actualiza defaults antiguos sin tocar secretos ni proyectos.

    Versiones anteriores guardaban ``cloudflare_steps=3``/``4``,
    ``neurons_per_image=134``/``58`` y estilos visuales previos con frases
    negativas que FLUX interpretaba mal (``pure solid white background``,
    ``no random crowns``). La calidad nativa de FLUX.1 Schnell usa 4 pasos y
    173 neuronas por imagen 1024x1024.
    """

    legacy_visual_style = (
        "clean 2D European ligne claire storybook illustration, crisp thin "
        "dark-brown ink outlines, flat warm pastel and earthy watercolor colors, "
        "bright airy daylight lighting, subtle cel-shading, warm cream and "
        "neutral white interior tones, wide horizontal composition centered with "
        "breathing room top and bottom, full-scene background, modern friendly "
        "editorial art style, no 3D render, no photorealism, no dark moody "
        "shadows, no text, no watermark"
    )
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE app_settings SET value = :new "
                    "WHERE key = 'cloudflare_steps' AND value IN ('3', '4')"
                ),
                {"new": str(settings.cloudflare_steps)},
            )
            connection.execute(
                text(
                    "UPDATE app_settings SET value = :new "
                    "WHERE key = 'neurons_per_image' AND value IN ('58', '134')"
                ),
                {"new": str(neurons_for_steps(settings.cloudflare_steps))},
            )
            connection.execute(
                text(
                    "UPDATE app_settings SET value = :new "
                    "WHERE key = 'visual_style' AND ("
                    "value = :legacy "
                    "OR value LIKE '%pure solid white background%' "
                    "OR value LIKE '%no random crowns%')"
                ),
                {"new": DEFAULT_VISUAL_STYLE, "legacy": legacy_visual_style},
            )
    except Exception:  # pragma: no cover - migración best effort
        logger.exception("No se pudieron migrar los defaults antiguos")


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
