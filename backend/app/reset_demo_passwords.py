"""Give every demo account (email ending in .test) its own new random password.

Run from the backend folder:  python -m app.reset_demo_passwords
Real users are not touched. The new passwords are printed once and saved to
backend/demo_credentials.txt (ignored by git).
"""

from app.core.security import generate_password, hash_password
from app.db.session import SessionLocal
from app.models import User
from app.seed import write_credentials


def run() -> None:
    db = SessionLocal()
    try:
        users = db.query(User).filter(User.email.like("%.test")).order_by(User.id).all()
        if not users:
            print("No demo accounts found")
            return
        rows: list[tuple[str, str, str]] = []
        for user in users:
            password = generate_password()
            user.hashed_password = hash_password(password)
            role = ",".join(sorted(r.role for r in user.roles))
            rows.append((user.email, role, password))
        db.commit()
        write_credentials(rows)
        print("Passwords reset. Shown once and saved to backend/demo_credentials.txt")
        for email, role, password in rows:
            print(f"  {email:<24} {role:<20} {password}")
    finally:
        db.close()


if __name__ == "__main__":
    run()
