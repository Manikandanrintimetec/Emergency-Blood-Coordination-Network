"""Expire open offers past timeout and advance hospital search."""

from app.db.session import SessionLocal
from app.services.escalation_service import expire_due_offers


def run_offer_timeouts() -> int:
    db = SessionLocal()
    try:
        return expire_due_offers(db)
    finally:
        db.close()
