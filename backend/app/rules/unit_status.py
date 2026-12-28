from datetime import date

from app.core.enums import UnitStatus

# Manual stock changes only. Reservation, dispatch, receipt and clinical outcomes stay on their own paths.
MANUAL_STATUS_CHANGES: dict[str, tuple[str, ...]] = {
    UnitStatus.AVAILABLE.value: (
        UnitStatus.UNAVAILABLE.value,
        UnitStatus.QUARANTINED.value,
        UnitStatus.DISCARDED.value,
    ),
    UnitStatus.UNAVAILABLE.value: (
        UnitStatus.AVAILABLE.value,
        UnitStatus.QUARANTINED.value,
        UnitStatus.DISCARDED.value,
    ),
    UnitStatus.QUARANTINED.value: (UnitStatus.DISCARDED.value,),
    UnitStatus.RETURNED.value: (
        UnitStatus.AVAILABLE.value,
        UnitStatus.QUARANTINED.value,
        UnitStatus.DISCARDED.value,
    ),
}


def manual_status_options(status: str, expires_at: date, today: date | None = None) -> list[str]:
    options = list(MANUAL_STATUS_CHANGES.get(status, ()))
    if expires_at < (today or date.today()) and UnitStatus.AVAILABLE.value in options:
        options.remove(UnitStatus.AVAILABLE.value)
    return options
