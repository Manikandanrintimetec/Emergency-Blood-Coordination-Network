from sqlalchemy.orm import Session

from app.notifications.composite import CompositeNotificationService
from app.notifications.email_stub import EmailNotificationService
from app.notifications.in_app import InAppNotificationService
from app.notifications.sms_stub import SmsNotificationService


def build_notifier(db: Session) -> CompositeNotificationService:
    return CompositeNotificationService(
        InAppNotificationService(db),
        EmailNotificationService(),
        SmsNotificationService(),
    )
