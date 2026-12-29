from datetime import datetime, timedelta, timezone

from app.core.enums import Priority, RequestStatus, ScreeningDecision
from app.models import NetworkConfig, Request

# Requests still looking for units. Only these may take new reservations or donor invitations.
OPEN_REQUEST_STATUSES = frozenset(
    {
        RequestStatus.SEARCHING.value,
        RequestStatus.PARTIALLY_FULFILLED.value,
        RequestStatus.DONOR_OUTREACH.value,
        RequestStatus.AWAITING_DONOR_UNITS.value,
    }
)


def request_is_open(req: Request) -> bool:
    status = getattr(req, "status", None)
    return status is None or status in OPEN_REQUEST_STATUSES


def donor_outreach_allowed(req: Request, cfg: NetworkConfig, now: datetime | None = None) -> tuple[bool, str]:
    """Hospital search must leave shortage; never for critical; need lead time before needed_by."""
    now = now or datetime.now(timezone.utc)
    if req.remaining_shortage <= 0:
        return False, "No remaining shortage"
    if not request_is_open(req):
        return False, f"Request is {req.status}"
    if req.priority == Priority.CRITICAL.value:
        return False, "Critical requests never wait for donations"
    needed = req.needed_by
    if needed.tzinfo is None:
        needed = needed.replace(tzinfo=timezone.utc)
    if needed - now < timedelta(hours=cfg.donor_lead_time_hours):
        return False, f"Need at least {cfg.donor_lead_time_hours}h before needed_by"
    return True, "ok"


def invite_count_for_shortage(shortage: int, per_unit: int) -> int:
    return shortage * per_unit


def within_donor_radius(distance: float, max_radius_km: float) -> bool:
    return distance <= max_radius_km


def as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def deferral_reason(
    decision: str, decided_at: datetime, temporary_days: int, now: datetime | None = None
) -> str | None:
    """Why an earlier screening decision still keeps a donor out of invitations."""
    now = now or datetime.now(timezone.utc)
    if decision == ScreeningDecision.PERMANENT_DEFERRAL.value:
        return "Permanently deferred at screening"
    if decision == ScreeningDecision.TEMPORARY_DEFERRAL.value:
        until = as_utc(decided_at) + timedelta(days=temporary_days)
        if now < until:
            return f"Temporarily deferred until {until.date().isoformat()}"
    return None


def slot_problem(slot_at: datetime, needed_by: datetime | None, now: datetime | None = None) -> str | None:
    now = now or datetime.now(timezone.utc)
    slot_at = as_utc(slot_at)
    if slot_at <= now:
        return "Choose a slot in the future"
    if needed_by is not None and slot_at >= as_utc(needed_by):
        return "Choose a slot before the blood is needed"
    return None


def booking_slots(needed_by: datetime | None = None, now: datetime | None = None) -> list[datetime]:
    """Demo slots on the next three mornings that fall before the blood is needed."""
    now = now or datetime.now(timezone.utc)
    slots = [(now + timedelta(days=day)).replace(hour=9, minute=0, second=0, microsecond=0) for day in (1, 2, 3)]
    return [slot for slot in slots if slot_problem(slot, needed_by, now) is None]
