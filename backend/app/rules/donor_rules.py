from datetime import datetime, timedelta, timezone

from app.core.enums import Priority
from app.models import NetworkConfig, Request


def donor_outreach_allowed(req: Request, cfg: NetworkConfig, now: datetime | None = None) -> tuple[bool, str]:
    """Hospital search must leave shortage; never for critical; need lead time before needed_by."""
    now = now or datetime.now(timezone.utc)
    if req.remaining_shortage <= 0:
        return False, "No remaining shortage"
    if req.priority == Priority.CRITICAL.value:
        return False, "Critical requests never wait for donations"
    needed = req.needed_by
    if needed.tzinfo is None:
        needed = needed.replace(tzinfo=timezone.utc)
    if needed - now < timedelta(hours=cfg.donor_lead_time_hours):
        return False, f"Need at least {cfg.donor_lead_time_hours}h before needed_by"
    return True, "ok"


def invite_count_for_shortage(shortage: int) -> int:
    return max(shortage * 3, shortage)
