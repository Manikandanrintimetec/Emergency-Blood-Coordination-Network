import logging

from app.notifications.masking import mask_contact

logger = logging.getLogger("ebcn.notifications.sms")


class SmsNotificationService:
    """Production would use DLT-registered SMS. MVP logs only."""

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
            "SMS stub phone=%s user=%s hospital=%s title=%s body=%s",
            mask_contact(phone),
            user_id,
            hospital_id,
            title,
            body,
        )
