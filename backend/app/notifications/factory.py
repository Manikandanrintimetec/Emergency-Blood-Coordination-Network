from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.notifications.base import INotificationService
from app.notifications.composite import CompositeNotificationService
from app.notifications.email_stub import EmailNotificationService
from app.notifications.http_sms import HttpSmsNotificationService
from app.notifications.in_app import InAppNotificationService
from app.notifications.sms_stub import SmsNotificationService
from app.notifications.smtp_email import SmtpEmailNotificationService


def _email_service(db: Session) -> INotificationService:
    settings = get_settings()
    if settings.smtp_host and (settings.smtp_from or settings.smtp_username):
        return SmtpEmailNotificationService(db, settings)
    return EmailNotificationService()


def _sms_service() -> INotificationService:
    settings = get_settings()
    if settings.sms_webhook_url:
        return HttpSmsNotificationService(settings)
    return SmsNotificationService()


def build_notifier(db: Session) -> CompositeNotificationService:
    return CompositeNotificationService(
        InAppNotificationService(db),
        _email_service(db),
        _sms_service(),
    )
