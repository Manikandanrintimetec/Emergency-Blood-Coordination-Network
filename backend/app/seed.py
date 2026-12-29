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
    ("lab@citycare.test", "City Care Lab Technician", 0, RoleName.LAB_TECHNICIAN.value, None),
    ("admin@citycare.test", "City Care Admin", 0, RoleName.HOSPITAL_ADMIN.value, None),
    ("officer@harbor.test", "Harbor Officer", 1, RoleName.BLOOD_BANK_OFFICER.value, None),
    ("doc@harbor.test", "Harbor Medical Officer", 1, RoleName.MEDICAL_OFFICER.value, None),
    ("admin@harbor.test", "Harbor Admin", 1, RoleName.HOSPITAL_ADMIN.value, None),
    ("officer@metro.test", "Metro Officer", 2, RoleName.BLOOD_BANK_OFFICER.value, None),
    ("doc@metro.test", "Metro Medical Officer", 2, RoleName.MEDICAL_OFFICER.value, None),
    ("admin@metro.test", "Metro Admin", 2, RoleName.HOSPITAL_ADMIN.value, None),
    ("officer@eastside.test", "Eastside Officer", 3, RoleName.BLOOD_BANK_OFFICER.value, None),
    ("doc@eastside.test", "Eastside Medical Officer", 3, RoleName.MEDICAL_OFFICER.value, None),
    ("admin@eastside.test", "Eastside Admin", 3, RoleName.HOSPITAL_ADMIN.value, None),
    ("officer@northline.test", "Northline Officer", 4, RoleName.BLOOD_BANK_OFFICER.value, None),
    ("doc@northline.test", "Northline Medical Officer", 4, RoleName.MEDICAL_OFFICER.value, None),
    ("admin@northline.test", "Northline Admin", 4, RoleName.HOSPITAL_ADMIN.value, None),
    ("officer@lakeview.test", "Lakeview Officer", 5, RoleName.BLOOD_BANK_OFFICER.value, None),
    ("doc@lakeview.test", "Lakeview Medical Officer", 5, RoleName.MEDICAL_OFFICER.value, None),
    ("admin@lakeview.test", "Lakeview Admin", 5, RoleName.HOSPITAL_ADMIN.value, None),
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


# Available AB+ red cells kept ready so the surrounding-hospital flow can be run at least 10 times.
TEST_AB_PLUS = {
    "City Care Hospital": 12,
    "Harbor Blood Centre": 18,
    "Metro General": 18,
    "Eastside Medical": 12,
    "Northline Hospital": 6,
    "Lakeview Clinic Blood Bank": 6,
}

# Every hospital keeps this many available red cells of each group, so any request can search nearby.
MIN_AVAILABLE_RED_CELLS = 2
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
GROUP_CODE = {
    "A+": "AP",
    "A-": "AN",
    "B+": "BP",
    "B-": "BN",
    "AB+": "AB",
    "AB-": "ABN",
    "O+": "OP",
    "O-": "ON",
}


def write_credentials(rows: list[tuple[str, str, str]]) -> None:
    existing: dict[str, tuple[str, str, str]] = {}
    order: list[str] = []
    if CREDENTIALS_FILE.exists():
        for line in CREDENTIALS_FILE.read_text(encoding="utf-8").splitlines():
            if "|" not in line or line.lstrip().startswith("#"):
                continue
            email, role, password = [part.strip() for part in line.split("|", 2)]
            existing[email] = (email, role, password)
            order.append(email)
    for email, role, password in rows:
        if email not in existing:
            order.append(email)
        existing[email] = (email, role, password)
    lines = ["# Demo logins. Development only. Do not commit or share.", "# email | role | password"]
    lines += [f"{email} | {role} | {password}" for email, role, password in (existing[email] for email in order)]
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


def _available_red_cells(db: Session, hospital_id: int, blood_group: str) -> int:
    return (
        db.query(BloodUnit)
        .filter(
            BloodUnit.hospital_id == hospital_id,
            BloodUnit.blood_group == blood_group,
            BloodUnit.component == "RED_CELLS",
            BloodUnit.status == "Available",
            BloodUnit.expires_at >= date.today(),
        )
        .count()
    )


def _top_up_group(db: Session, hospital: Hospital, blood_group: str, target: int) -> int:
    """Add available red cells until this hospital has `target` offerable units of one group."""
    added = 0
    available = _available_red_cells(db, hospital.id, blood_group)
    prefix = hospital.licence_number.split("-")[1]
    token = GROUP_CODE[blood_group]
    n = 1
    while available < target:
        code = f"{prefix}-{token}-{n:03d}"
        n += 1
        if db.query(BloodUnit).filter(BloodUnit.unit_code == code).first():
            continue
        db.add(
            BloodUnit(
                unit_code=code,
                hospital_id=hospital.id,
                blood_group=blood_group,
                component="RED_CELLS",
                expires_at=date.today() + timedelta(days=30),
                status="Available",
            )
        )
        available += 1
        added += 1
    return added


def ensure_testing_stock(db: Session) -> int:
    """Top up available red cells and refresh stale confirmations. Does not change units already in use."""
    now = datetime.now(timezone.utc)
    added = 0
    hospitals = {h.name: h for h in db.query(Hospital).all()}
    for name, hospital in hospitals.items():
        hospital.stock_confirmed_at = now
        for blood_group in BLOOD_GROUPS:
            target = MIN_AVAILABLE_RED_CELLS
            if blood_group == "AB+":
                target = max(target, TEST_AB_PLUS.get(name, MIN_AVAILABLE_RED_CELLS))
            added += _top_up_group(db, hospital, blood_group, target)
    return added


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
        added = ensure_testing_stock(db)
        db.commit()
        if added:
            print(f"Added {added} test units and refreshed stock confirmations")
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
