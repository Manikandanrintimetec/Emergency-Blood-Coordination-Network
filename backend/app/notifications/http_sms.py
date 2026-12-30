"""HTTP/DLT SMS notification adapter when SMS_WEBHOOK_URL is configured."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.core.config import Settings
from app.notifications.masking import mask_contact

logger = logging.getLogger("ebcn.notifications.sms")
_sender = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ebcn-sms")


def _deliver(settings: Settings, phone: str, title: str, body: str) -> None:
    headers = {"Content-Type": "application/json"}
    if settings.sms_api_key:
        headers["Authorization"] = f"Bearer {settings.sms_api_key}"
    payload = {
        "to": phone,
        "sender_id": settings.sms_sender_id,
        "template_id": settings.sms_dlt_template_id,
        "message": f"{title}: {body}",
    }
    try:
        resp = httpx.post(settings.sms_webhook_url, json=payload, headers=headers, timeout=5.0)
        if resp.status_code >= 400:
            logger.warning("SMS gateway returned %s for phone=%s", resp.status_code, mask_contact(phone))
    except httpx.HTTPError as exc:
        logger.warning("SMS delivery failed for phone=%s: %s", mask_contact(phone), type(exc).__name__)


class HttpSmsNotificationService:
    """Dispatches DLT-templated SMS via configured HTTP gateway."""

    def __init__(self, settings: Settings):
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
        if not phone:
            return
        _sender.submit(_deliver, self.settings, phone.strip(), title, body)

