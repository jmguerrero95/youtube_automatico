"""Control de cuota diaria de Cloudflare Workers AI."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import DailyUsage
from ..providers.base import ProviderQuotaError


class UsageTracker:
    """Registra imágenes/neuronas y aplica el reinicio a las 00:00 UTC."""

    def __init__(self, settings: Settings) -> None:
        """Inicializa el contador.

        Args:
            settings: Configuración con límite y coste por imagen.
        """

        self.limit = settings.daily_neuron_limit
        self.cost = settings.neurons_per_image

    @staticmethod
    def today_utc() -> date:
        """Fecha UTC actual."""

        return datetime.now(timezone.utc).date()

    @staticmethod
    def resets_at() -> datetime:
        """Próximo reinicio de cuota (medianoche UTC)."""

        current = datetime.now(timezone.utc)
        tomorrow = current.date() + timedelta(days=1)
        return datetime.combine(tomorrow, time.min, tzinfo=timezone.utc)

    def get_or_create(self, db: Session, usage_date: date | None = None) -> DailyUsage:
        """Obtiene o crea el registro del día.

        Args:
            db: Sesión SQLAlchemy.
            usage_date: Fecha opcional (por defecto hoy UTC).

        Returns:
            Registro diario.
        """

        target = usage_date or self.today_utc()
        usage = db.scalar(
            select(DailyUsage).where(DailyUsage.usage_date == target)
        )
        if usage is None:
            usage = DailyUsage(usage_date=target, images_generated=0, neurons_used=0)
            db.add(usage)
            db.flush()
        return usage

    @property
    def images_per_day(self) -> int:
        """Número máximo de imágenes gratuitas estimadas."""

        return self.limit // max(1, self.cost)

    def assert_available(self, db: Session, images: int = 1) -> DailyUsage:
        """Comprueba que la cuota alcanza para N imágenes.

        Args:
            db: Sesión SQLAlchemy.
            images: Imágenes a generar.

        Returns:
            Registro diario si hay espacio.

        Raises:
            ProviderQuotaError: Si se supera el límite diario.
        """

        usage = self.get_or_create(db)
        needed = images * self.cost
        if usage.neurons_used + needed > self.limit:
            raise ProviderQuotaError(
                "Cuota diaria de Cloudflare agotada "
                f"({usage.neurons_used}/{self.limit} neurons). "
                "Se reinicia a las 00:00 UTC."
            )
        return usage

    def record(self, db: Session, images: int = 1) -> DailyUsage:
        """Registra imágenes generadas.

        Args:
            db: Sesión SQLAlchemy.
            images: Cantidad de imágenes.

        Returns:
            Registro actualizado.
        """

        usage = self.get_or_create(db)
        usage.images_generated += max(0, images)
        usage.neurons_used += max(0, images) * self.cost
        db.add(usage)
        db.flush()
        return usage

    def to_dict(self, db: Session) -> dict[str, object]:
        """Serializa el estado de cuota para la API y el dashboard."""

        usage = self.get_or_create(db)
        remaining_neurons = max(0, self.limit - usage.neurons_used)
        return {
            "usage_date": usage.usage_date,
            "images_generated": usage.images_generated,
            "neurons_used": usage.neurons_used,
            "neuron_limit": self.limit,
            "neurons_remaining": remaining_neurons,
            "images_remaining": remaining_neurons // max(1, self.cost),
            "percent_used": round(
                min(100.0, usage.neurons_used / max(1, self.limit) * 100), 2
            ),
            "resets_at_utc": self.resets_at(),
            "neurons_per_image": self.cost,
        }
