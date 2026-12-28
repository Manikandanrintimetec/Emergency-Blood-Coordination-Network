from datetime import datetime, timedelta, timezone

from app.core.enums import Priority
from app.models import NetworkConfig


def hold_minutes(priority: str, cfg: NetworkConfig) -> int:
    """How long a reservation is held for dispatch, by request priority (configurable)."""
    if priority == Priority.CRITICAL.value:
        return cfg.hold_critical_minutes
    if priority == Priority.URGENT.value:
        return cfg.hold_urgent_minutes
    return cfg.hold_normal_minutes


def hold_deadline(
    priority: str,
    cfg: NetworkConfig,
    needed_by: datetime,
    now: datetime | None = None,
) -> datetime:
    """Hold ends at the priority duration, or earlier if needed-by minus the configured cutoff is sooner."""
    now = now or datetime.now(timezone.utc)
    deadline = now + timedelta(minutes=hold_minutes(priority, cfg))
    if needed_by.tzinfo is None:
        needed_by = needed_by.replace(tzinfo=timezone.utc)
    cutoff = getattr(cfg, "hold_cutoff_before_needed_by_minutes", 0) or 0
    cap = needed_by - timedelta(minutes=cutoff)
    if cap < deadline:
        deadline = cap
    if deadline < now:
        return now
    return deadline


def donor_hold_deadline(cfg: NetworkConfig, needed_by: datetime, now: datetime | None = None) -> datetime:
    """Once a planned request waits on donors, keep its units until needed-by minus the configured cutoff."""
    now = now or datetime.now(timezone.utc)
    if needed_by.tzinfo is None:
        needed_by = needed_by.replace(tzinfo=timezone.utc)
    cutoff = getattr(cfg, "hold_cutoff_before_needed_by_minutes", 0) or 0
    return max(needed_by - timedelta(minutes=cutoff), now)
