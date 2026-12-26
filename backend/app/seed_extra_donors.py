"""Add any missing demo donors to an already-seeded database, each with its own random password."""

from app.db.session import SessionLocal
from app.models import Hospital
from app.seed import CREDENTIALS_FILE, ensure_demo_users, write_credentials


def run() -> None:
    db = SessionLocal()
    try:
        hospitals = db.query(Hospital).order_by(Hospital.id).all()
        created = ensure_demo_users(db, hospitals)
        db.commit()
        if not created:
            print("Demo users already present")
            return
        write_credentials(created)
        print(f"Added {len(created)} demo user(s). Passwords saved to {CREDENTIALS_FILE.name}")
    finally:
        db.close()


if __name__ == "__main__":
    run()
