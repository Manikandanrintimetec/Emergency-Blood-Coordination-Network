import logging

from app.notifications.masking import mask_contact

logger = logging.getLogger("ebcn.notifications.email")


class EmailNotificationService:
    """MVP stub — logs email instead of sending SMS/SMTP."""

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
        logger.info(
            "EMAIL stub to=%s user=%s hospital=%s title=%s body=%s",
            mask_contact(email),
            user_id,
            hospital_id,
            title,
            body,
        )
