from datetime import datetime, timedelta, timezone, tzinfo
from typing import Protocol


class IAIService(Protocol):
    def draft_request(self, free_text: str, utc_offset_minutes: int | None = None) -> dict: ...

    def summarize_shortage(self, request_payload: dict) -> str: ...

    def operational_insights(self, stats: dict) -> str: ...

    def interpret(self, message: str, context: str = "", utc_offset_minutes: int | None = None) -> dict: ...


def staff_zone(utc_offset_minutes: int | None = None) -> tzinfo:
    """The staff member's time zone, or the server's own when the browser did not send one."""
    if utc_offset_minutes is None:
        return datetime.now().astimezone().tzinfo or timezone.utc
    return timezone(timedelta(minutes=utc_offset_minutes))
