"""Seed demo hospitals, blood units and demo users.

Every demo user gets its own random password. The passwords are printed once and saved
to backend/demo_credentials.txt (ignored by git). Re-running only creates what is missing.
"""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.enums import RoleName
from app.core.security import generate_password, hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models import BloodUnit, Donor, Hospital, User, UserRole
from app.services.config_service import get_or_create_config

CREDENTIALS_FILE = Path(__file__).resolve().parents[1] / "demo_credentials.txt"

# Approx coords around Chennai
HOSPITALS = [
    ("City Care Hospital", "LIC-CC-001", "Anna Nagar, Chennai", 13.0850, 80.2101),
    ("Harbor Blood Centre", "LIC-HB-002", "Royapuram, Chennai", 13.1130, 80.2940),
    ("Metro General", "LIC-MG-003", "T Nagar, Chennai", 13.0418, 80.2341),
    ("Eastside Medical", "LIC-EM-004", "Sholinganallur, Chennai", 12.9010, 80.2279),
    ("Northline Hospital", "LIC-NL-005", "Madhavaram, Chennai", 13.1480, 80.2310),
    ("Lakeview Clinic Blood Bank", "LIC-LV-006", "Porur, Chennai", 13.0380, 80.1560),
]

# (email, full name, hospital index or None, role, donor profile or None)
DEMO_USERS = [
    ("admin@ebcn.test", "Platform Admin", None, RoleName.PLATFORM_ADMIN.value, None),
    ("priya@citycare.test", "Priya (Blood Bank Officer)", 0, RoleName.BLOOD_BANK_OFFICER.value, None),
    ("rao@citycare.test", "Dr. Rao (Medical Officer)", 0, RoleName.MEDICAL_OFFICER.value, None),
    ("admin@citycare.test", "City Care Admin", 0, RoleName.HOSPITAL_ADMIN.value, None),
    ("officer@harbor.test", "Harbor Officer", 1, RoleName.BLOOD_BANK_OFFICER.value, None),
    ("officer@metro.test", "Metro Officer", 2, RoleName.BLOOD_BANK_OFFICER.value, None),
    (
        "donor.ab@ebcn.test",
        "Ananya Donor",
        None,
        RoleName.DONOR.value,
        {"pincode": "600040", "age": 29, "weight_kg": 58, "days_since_donation": 120},
    ),
    (
        "donor2.ab@ebcn.test",
        "Vikram Donor",
        None,
        RoleName.DONOR.value,
        {"pincode": "600028", "age": 41, "weight_kg": 72, "days_since_donation": 200},
    ),
    (
        "donor3.ab@ebcn.test",
        "Meera Donor",
        None,
        RoleName.DONOR.value,
        {"pincode": "600017", "age": 34, "weight_kg": 61, "days_since_donation": 150},
    ),
]


def write_credentials(rows: list[tuple[str, str, str]]) -> None:
    lines = ["# Demo logins. Development only. Do not commit or share.", "# email | role | password"]
    lines += [f"{email} | {role} | {password}" for email, role, password in rows]
    CREDENTIALS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _seed_hospitals_and_units(db: Session) -> list[Hospital]:
    get_or_create_config(db)
    now = datetime.now(timezone.utc)
    hospitals: list[Hospital] = []
    for name, lic, addr, lat, lng in HOSPITALS:
        h = Hospital(
            name=name,
            licence_number=lic,
            address=addr,
            latitude=lat,
            longitude=lng,
            status="active",
            is_blood_centre=True,
            stock_confirmed_at=now,
        )
        db.add(h)
        hospitals.append(h)
    db.flush()

    city, harbor, metro = hospitals[0], hospitals[1], hospitals[2]
    units = [
        (city, "CC-2026-0142", "AB+", date.today() + timedelta(days=25)),
        (city, "CC-2026-0143", "O+", date.today() + timedelta(days=18)),
        (harbor, "HB-2026-0088", "AB+", date.today() + timedelta(days=30)),
        (harbor, "HB-2026-0089", "AB+", date.today() + timedelta(days=22)),
        (harbor, "HB-2026-0090", "AB+", date.today() + timedelta(days=12)),
        (metro, "MG-2026-0201", "AB+", date.today() + timedelta(days=20)),
        (metro, "MG-2026-0202", "AB+", date.today() + timedelta(days=15)),
        (metro, "MG-2026-0203", "A+", date.today() + timedelta(days=10)),
        (hospitals[3], "EM-2026-0301", "AB+", date.today() + timedelta(days=28)),
        (hospitals[4], "NL-2026-0401", "O-", date.today() + timedelta(days=14)),
    ]
    for hospital, code, group, exp in units:
        db.add(
            BloodUnit(
                unit_code=code,
                hospital_id=hospital.id,
                blood_group=group,
                component="RED_CELLS",
                expires_at=exp,
                status="Available",
            )
        )
    return hospitals


def ensure_demo_users(db: Session, hospitals: list[Hospital]) -> list[tuple[str, str, str]]:
    """Create any missing demo user with its own random password. Returns (email, role, password)."""
    created: list[tuple[str, str, str]] = []
    for email, name, hospital_index, role, donor in DEMO_USERS:
        if db.query(User).filter(User.email == email).first():
            continue
        password = generate_password()
        user = User(
            email=email,
            full_name=name,
            hashed_password=hash_password(password),
            hospital_id=hospitals[hospital_index].id if hospital_index is not None else None,
        )
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role=role))
        if donor:
            db.add(
                Donor(
                    user_id=user.id,
                    blood_group="AB+",
                    home_pincode=donor["pincode"],
                    age=donor["age"],
                    weight_kg=donor["weight_kg"],
                    last_donation_date=date.today() - timedelta(days=donor["days_since_donation"]),
                    available=True,
                    consent=True,
                )
            )
        created.append((email, role, password))
    return created


def run() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        hospitals = db.query(Hospital).order_by(Hospital.id).all()
        if not hospitals:
            hospitals = _seed_hospitals_and_units(db)
        created = ensure_demo_users(db, hospitals)
        db.commit()
        if not created:
            print("Seed skipped: hospitals and demo users already exist")
            return
        write_credentials(created)
        print("Seed complete. Passwords are shown once and saved to backend/demo_credentials.txt")
        for email, role, password in created:
            print(f"  {email:<24} {role:<20} {password}")
    finally:
        db.close()


if __name__ == "__main__":
    run()
