from typing import Protocol


class INotificationService(Protocol):
    def notify(
        self,
        *,
        title: str,
        body: str,
        user_id: int | None = None,
        hospital_id: int | None = None,
        email: str | None = None,
        phone: str | None = None,
    ) -> None: ...
