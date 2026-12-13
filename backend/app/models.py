"""Modelos ORM de Católico Video Studio."""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeEngine

from .database import Base


def utcnow() -> datetime:
    """Devuelve la fecha/hora actual en UTC."""

    return datetime.now(timezone.utc)


class ProjectStatus(str, enum.Enum):
    """Estados de la máquina de estados de un proyecto."""

    DRAFT = "draft"
    QUEUED = "queued"
    GENERATING_AUDIO = "generating_audio"
    GENERATING_IMAGES = "generating_images"
    AWAITING_REVIEW = "awaiting_review"
    RENDERING = "rendering"
    COMPLETED = "completed"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    ERROR = "error"


class SceneKind(str, enum.Enum):
    """Tipos de escena soportados por el guion."""

    NORMAL = "normal"
    QUOTE = "quote"


class SceneStatus(str, enum.Enum):
    """Estado de preparación de una escena."""

    PENDING = "pending"
    AUDIO_READY = "audio_ready"
    IMAGE_READY = "image_ready"
    ANIMATED = "animated"
    RENDERED = "rendered"
    ERROR = "error"


class AssetKind(str, enum.Enum):
    """Tipos de activos persistentes."""

    MUSIC = "music"
    PARCHMENT = "parchment"
    SEAL = "seal"


def _enum_column(enum_class: type[enum.Enum], length: int = 40) -> TypeEngine:
    """Construye una columna Enum portable para SQLite.

    Args:
        enum_class: Enumeración a persistir.
        length: Longitud máxima del texto.

    Returns:
        Tipo SQLAlchemy configurado con los valores (no los nombres) del Enum.
    """

    return SAEnum(
        enum_class,
        native_enum=False,
        values_callable=lambda values: [item.value for item in values],
        length=length,
    )


class Project(Base):
    """Proyecto de vídeo completo.

    Attributes:
        id: Identificador UUID.
        title: Título editable.
        status: Estado actual del pipeline.
        script_text: Guion en formato de etiquetas.
        script_hash: Hash del guion para detectar cambios.
        voice: Voz de edge-tts.
        voice_rate: Velocidad de la voz.
        visual_style: Estilo visual base.
        persona: Ficha de personaje opcional.
        music_asset_id: Pista musical asignada.
        parchment_asset_id: Textura de pergamino asignada.
        seal_asset_id: Sello del canal.
        pause_for_review: Si detiene el pipeline en revisión visual.
        review_approved: Si el usuario aprobó la hoja de contacto.
        generate_short: Si debe compilar un Short 9:16.
        is_paused: Bandera de pausa solicitada.
        cancel_requested: Bandera de cancelación solicitada.
        progress: Progreso 0..100.
        current_stage: Etapa legible actual.
        duration_seconds: Duración final medida.
        estimated_duration_seconds: Estimación desde el guion.
        final_video_path: Ruta del vídeo 16:9.
        short_video_path: Ruta del Short 9:16.
        subtitles_path: Ruta del SRT maestro.
        timestamps_path: Ruta de capítulos de YouTube.
        contact_sheet_path: Ruta de la hoja de contacto.
        log_path: Ruta del log persistente.
        chapters_json: Capítulos serializados.
        queue_position: Marca temporal de orden FIFO.
    """

    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    status: Mapped[ProjectStatus] = mapped_column(
        _enum_column(ProjectStatus), default=ProjectStatus.DRAFT, nullable=False
    )
    script_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    script_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    voice: Mapped[str] = mapped_column(String(120), nullable=False)
    voice_rate: Mapped[str] = mapped_column(String(16), default="-4%", nullable=False)
    visual_style: Mapped[str] = mapped_column(Text, default="", nullable=False)
    persona: Mapped[str] = mapped_column(Text, default="", nullable=False)

    music_asset_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assets.id", ondelete="SET NULL"), nullable=True
    )
    parchment_asset_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assets.id", ondelete="SET NULL"), nullable=True
    )
    seal_asset_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assets.id", ondelete="SET NULL"), nullable=True
    )

    pause_for_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    review_approved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    generate_short: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_paused: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_stage: Mapped[str] = mapped_column(String(120), default="Borrador")
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_duration_seconds: Mapped[float] = mapped_column(
        Float, default=0.0, nullable=False
    )

    final_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    short_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtitles_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamps_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact_sheet_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    log_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    chapters_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    queue_position: Mapped[float | None] = mapped_column(Float, nullable=True)

    scenes: Mapped[list["Scene"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="Scene.index",
        lazy="selectin",
    )

    __table_args__ = (Index("ix_projects_status_queue", "status", "queue_position"),)


class Scene(Base):
    """Escena individual del guion y sus artefactos multimedia."""

    __tablename__ = "scenes"
    __table_args__ = (
        UniqueConstraint("project_id", "index", name="uq_scene_project_index"),
        Index("ix_scenes_project", "project_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[SceneKind] = mapped_column(
        _enum_column(SceneKind), default=SceneKind.NORMAL, nullable=False
    )
    status: Mapped[SceneStatus] = mapped_column(
        _enum_column(SceneStatus), default=SceneStatus.PENDING, nullable=False
    )
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    chapter_title: Mapped[str | None] = mapped_column(String(240), nullable=True)
    quote_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    quote_reference: Mapped[str | None] = mapped_column(String(240), nullable=True)
    is_short: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    audio_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    srt_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_image_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_16x9_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_9x16_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    quote_image_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    animation_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    clip_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    short_animation_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    short_clip_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    audio_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    image_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    project: Mapped[Project] = relationship(back_populates="scenes")


class Asset(Base):
    """Activo subido por el usuario (música, pergamino o sello)."""

    __tablename__ = "assets"
    __table_args__ = (Index("ix_assets_kind", "kind"),)

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    kind: Mapped[AssetKind] = mapped_column(_enum_column(AssetKind), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(240), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DailyUsage(Base):
    """Consumo diario de neuronas de Cloudflare Workers AI."""

    __tablename__ = "daily_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usage_date: Mapped[date] = mapped_column(Date, unique=True, nullable=False)
    images_generated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    neurons_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AppSettings(Base):
    """Pares clave/valor editables desde el dashboard."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
