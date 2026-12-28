from app.notifications.base import INotificationService


class CompositeNotificationService:
    def __init__(self, *services: INotificationService):
        self.services = services

    def notify(
        self,
        *,
        title: str,
        body: str,
        user_id: int | None = None,
        hospital_id: int | None = None,
        email: str | None = None,
        phone: str | None = None,
    ) -> None:
        for svc in self.services:
            svc.notify(
                title=title,
                body=body,
                user_id=user_id,
                hospital_id=hospital_id,
                email=email,
                phone=phone,
            )
