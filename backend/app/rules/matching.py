from datetime import date, datetime, timedelta, timezone

from app.core.enums import UnitStatus
from app.models import BloodUnit, Hospital, NetworkConfig


def freshness_penalty(hospital: Hospital, config: NetworkConfig, now: datetime | None = None) -> int:
    """0 when confirmed inside the warning window, 1 when stale but still searchable."""
    now = now or datetime.now(timezone.utc)
    confirmed = hospital.stock_confirmed_at
    if confirmed is None:
        return 1
    if confirmed.tzinfo is None:
        confirmed = confirmed.replace(tzinfo=timezone.utc)
    if now - confirmed > timedelta(hours=config.stale_stock_warning_hours):
        return 1
    return 0


def stock_fresh_enough(hospital: Hospital, config: NetworkConfig, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    if hospital.stock_confirmed_at is None:
        return False
    confirmed = hospital.stock_confirmed_at
    if confirmed.tzinfo is None:
        confirmed = confirmed.replace(tzinfo=timezone.utc)
    age = now - confirmed
    return age <= timedelta(hours=config.stale_stock_exclude_hours)


def unit_is_offerable(unit: BloodUnit, today: date | None = None) -> bool:
    today = today or date.today()
    return unit.status == UnitStatus.AVAILABLE.value and unit.expires_at >= today
