"""Private doctor-note files for family requests. Staff of the owning hospital can open them."""

from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import RequestStatus
from app.models import Request, RequestDocument, User
from app.services.audit_service import log_action
from app.services.tracking_service import find_by_token

ALLOWED_TYPES = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
}
MAX_BYTES = 5 * 1024 * 1024


def _upload_root() -> Path:
    root = Path(get_settings().upload_dir)
    if not root.is_absolute():
        root = Path(__file__).resolve().parents[2] / root
    path = root / "request_docs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def document_for_request(db: Session, request_id: int) -> RequestDocument | None:
    return (
        db.query(RequestDocument)
        .filter(RequestDocument.request_id == request_id)
        .order_by(RequestDocument.id.desc())
        .first()
    )


def save_family_document(db: Session, request_id: int, tracking_token: str, upload: UploadFile) -> RequestDocument:
    link = find_by_token(db, tracking_token)
    if not link or link.request_id != request_id or link.revoked_at is not None:
        raise HTTPException(404, "Tracking link not found")
    req = db.get(Request, request_id)
    if not req or not req.is_public_submission:
        raise HTTPException(404, "Request not found")
    if req.status != RequestStatus.PENDING_VERIFICATION.value:
        raise HTTPException(400, "A doctor note can be attached only while the request is waiting for verification")
    content_type = (upload.content_type or "").lower()
    suffix = ALLOWED_TYPES.get(content_type)
    if suffix is None:
        raise HTTPException(400, "Attach a PDF, JPEG or PNG doctor note")
    data = upload.file.read(MAX_BYTES + 1)
    if not data:
        raise HTTPException(400, "The doctor note file is empty")
    if len(data) > MAX_BYTES:
        raise HTTPException(400, "The doctor note must be 5 MB or smaller")
    stored_name = f"{secrets.token_hex(16)}{suffix}"
    (_upload_root() / stored_name).write_bytes(data)
    existing = document_for_request(db, req.id)
    if existing:
        old = _upload_root() / existing.stored_name
        if old.exists():
            old.unlink()
        existing.original_name = (upload.filename or f"doctor-note{suffix}")[:255]
        existing.stored_name = stored_name
        existing.content_type = content_type
        existing.size_bytes = len(data)
        document = existing
    else:
        document = RequestDocument(
            request_id=req.id,
            original_name=(upload.filename or f"doctor-note{suffix}")[:255],
            stored_name=stored_name,
            content_type=content_type,
            size_bytes=len(data),
        )
        db.add(document)
    log_action(
        db,
        actor_id=None,
        action="public_request.document",
        entity_type="request",
        entity_id=req.public_code,
        hospital_id=req.hospital_id,
    )
    db.commit()
    db.refresh(document)
    return document


def open_document(db: Session, user: User, request_id: int) -> tuple[RequestDocument, Path]:
    req = db.get(Request, request_id)
    if not req:
        raise HTTPException(404, "Request not found")
    roles = {role.role for role in user.roles}
    if "platform_admin" not in roles and user.hospital_id != req.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    document = document_for_request(db, req.id)
    if not document:
        raise HTTPException(404, "No doctor note is attached")
    path = _upload_root() / document.stored_name
    if not path.exists():
        raise HTTPException(404, "The doctor note file is missing")
    return document, path
