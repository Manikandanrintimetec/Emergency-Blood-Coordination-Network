import logging
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

from sqlalchemy import event
from sqlalchemy.orm import Session, SessionTransaction

from app.core.config import Settings
from app.models import User
from app.notifications.masking import mask_contact

logger = logging.getLogger("ebcn.notifications.email")

_OUTBOX = "ebcn_email_outbox"
_sender = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ebcn-email")


def _deliver(settings: Settings, messages: list[EmailMessage]) -> None:
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_use_tls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            for message in messages:
                try:
                    smtp.send_message(message)
                except (smtplib.SMTPException, OSError, ValueError) as exc:
                    logger.warning("Email to=%s failed: %s", mask_contact(message["To"]), type(exc).__name__)
    except (smtplib.SMTPException, OSError) as exc:
        logger.warning("SMTP connection failed; %s email(s) not sent: %s", len(messages), type(exc).__name__)


def _send_after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return
    outbox = session.info.pop(_OUTBOX, None)
    if outbox and outbox[1]:
        _sender.submit(_deliver, *outbox)


def _drop_unsent(session: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is None:
        session.info.pop(_OUTBOX, None)


event.listen(Session, "after_commit", _send_after_commit)
event.listen(Session, "after_transaction_end", _drop_unsent)


class SmtpEmailNotificationService:
    """Queues email on the session and sends it only after the transaction commits."""

    def __init__(self, db: Session, settings: Settings):
        self.db = db
        self.settings = settings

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
        recipients = self._recipients(user_id, hospital_id, email, phone)
        if not recipients:
            return
        _settings, messages = self.db.info.setdefault(_OUTBOX, (self.settings, []))
        for recipient in recipients:
            if recipient.lower().endswith(".invalid"):
                continue
            message = EmailMessage()
            try:
                message["From"] = self.settings.smtp_from or self.settings.smtp_username
                message["To"] = recipient
                message["Subject"] = " ".join(title.split())
            except ValueError:
                logger.warning("Skipped an email with an invalid header to=%s", mask_contact(recipient))
                continue
            message.set_content(body)
            messages.append(message)

    def _recipients(
        self, user_id: int | None, hospital_id: int | None, email: str | None, phone: str | None
    ) -> list[str]:
        if email:
            return [email.strip()]
        if phone:
            return []
        active = self.db.query(User.email).filter(User.is_active.is_(True))
        if user_id is not None:
            return [row[0] for row in active.filter(User.id == user_id)]
        if hospital_id is not None:
            return [row[0] for row in active.filter(User.hospital_id == hospital_id)]
        return []
