from sqlalchemy.orm import Session

from app.models import Notification


class InAppNotificationService:
    def __init__(self, db: Session):
        self.db = db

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
        self.db.add(
            Notification(
                user_id=user_id,
                hospital_id=hospital_id,
                title=title,
                body=body,
            )
        )
