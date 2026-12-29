"""Hospital status, network configuration and staff account management."""

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.enums import HospitalStatus, RoleName
from app.core.security import hash_password
from app.models import Hospital, NetworkConfig, User, UserRole
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config
from app.services.offer_reservation_service import release_active_reservations_for_hospital

HOSPITAL_STAFF_ROLES = {
    RoleName.BLOOD_BANK_OFFICER.value,
    RoleName.MEDICAL_OFFICER.value,
    RoleName.HOSPITAL_ADMIN.value,
    RoleName.LAB_TECHNICIAN.value,
}
_OFFLINE_STATUSES = {HospitalStatus.SUSPENDED.value, HospitalStatus.DEACTIVATED.value}


def role_names(user: User) -> list[str]:
    return sorted(r.role for r in user.roles)


def is_platform_admin(user: User) -> bool:
    return RoleName.PLATFORM_ADMIN.value in role_names(user)


def get_hospital(db: Session, hospital_id: int | None) -> Hospital:
    if not hospital_id:
        raise HTTPException(400, "No hospital on account")
    hospital = db.get(Hospital, hospital_id)
    if not hospital:
        raise HTTPException(404, "Hospital not found")
    return hospital


def change_hospital_status(db: Session, actor: User, hospital_id: int, status: str) -> Hospital:
    hospital = db.get(Hospital, hospital_id)
    if not hospital:
        raise HTTPException(404, "Hospital not found")
    previous = hospital.status
    hospital.status = status
    released = release_active_reservations_for_hospital(db, hospital.id) if status in _OFFLINE_STATUSES else 0
    log_action(
        db,
        actor_id=actor.id,
        action="hospital.status",
        entity_type="hospital",
        entity_id=hospital.id,
        meta={"hospital": hospital.name, "from": previous, "to": status, "released_holds": released},
        hospital_id=hospital.id,
    )
    db.commit()
    db.refresh(hospital)
    return hospital


def update_network_config(db: Session, actor: User, changes: dict) -> NetworkConfig:
    cfg = get_or_create_config(db)
    min_age = changes.get("donor_min_age") or cfg.donor_min_age
    max_age = changes.get("donor_max_age") or cfg.donor_max_age
    if min_age > max_age:
        raise HTTPException(400, "Minimum donor age cannot be above the maximum donor age")
    applied: dict[str, dict] = {}
    for key, value in changes.items():
        if value is None:
            continue
        if key == "radius_ladder_km":
            value = ",".join(str(step) for step in value)
        previous = getattr(cfg, key)
        if previous != value:
            setattr(cfg, key, value)
            applied[key] = {"from": previous, "to": value}
    if applied:
        log_action(db, actor_id=actor.id, action="config.update", entity_type="network_config", entity_id=cfg.id, meta=applied)
    db.commit()
    db.refresh(cfg)
    return cfg


def _check_grantable(roles: list[str], grantable: set[str]) -> list[str]:
    if not set(roles) <= grantable:
        raise HTTPException(403, "You cannot grant one or more of these roles")
    return list(dict.fromkeys(roles))


def list_staff(db: Session, hospital_id: int) -> list[User]:
    hospital = get_hospital(db, hospital_id)
    return (
        db.query(User)
        .options(selectinload(User.roles))
        .filter(User.hospital_id == hospital.id)
        .order_by(User.is_active.desc(), User.full_name)
        .all()
    )


def create_staff(
    db: Session,
    actor: User,
    *,
    hospital_id: int | None,
    email: str,
    full_name: str,
    password: str,
    roles: list[str],
    grantable: set[str],
) -> User:
    roles = _check_grantable(roles, grantable)
    email = email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(400, "Email already registered")
    staff = User(
        email=email,
        full_name=full_name.strip(),
        hashed_password=hash_password(password),
        hospital_id=hospital_id,
        is_active=True,
        roles=[UserRole(role=role) for role in roles],
    )
    db.add(staff)
    try:
        db.flush()
        log_action(
            db,
            actor_id=actor.id,
            action="staff.create",
            entity_type="user",
            entity_id=staff.id,
            meta={"name": staff.full_name, "roles": roles},
            hospital_id=hospital_id,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email already registered")
    db.refresh(staff)
    return staff


def create_own_staff(db: Session, actor: User, **fields) -> User:
    platform = is_platform_admin(actor)
    if not actor.hospital_id and not platform:
        raise HTTPException(400, "No hospital on account")
    grantable = HOSPITAL_STAFF_ROLES | ({RoleName.PLATFORM_ADMIN.value} if platform else set())
    return create_staff(db, actor, hospital_id=actor.hospital_id, grantable=grantable, **fields)


def create_hospital_staff(db: Session, actor: User, hospital_id: int, **fields) -> User:
    hospital = get_hospital(db, hospital_id)
    return create_staff(db, actor, hospital_id=hospital.id, grantable=HOSPITAL_STAFF_ROLES, **fields)


def _managed_staff(db: Session, hospital_id: int, staff_id: int) -> User:
    staff = db.query(User).options(selectinload(User.roles)).filter(User.id == staff_id).first()
    if not staff or staff.hospital_id != hospital_id:
        raise HTTPException(404, "Staff member not found")
    if not set(role_names(staff)) <= HOSPITAL_STAFF_ROLES:
        raise HTTPException(403, "This account cannot be managed here")
    return staff


def reset_staff_password(db: Session, actor: User, hospital_id: int | None, staff_id: int, new_password: str) -> User:
    hospital = get_hospital(db, hospital_id)
    staff = _managed_staff(db, hospital.id, staff_id)
    if staff.id == actor.id:
        raise HTTPException(400, "Use Change password to update your own password")
    staff.hashed_password = hash_password(new_password)
    log_action(
        db,
        actor_id=actor.id,
        action="staff.password.reset",
        entity_type="user",
        entity_id=staff.id,
        meta={"name": staff.full_name},
        hospital_id=hospital.id,
    )
    db.commit()
    db.refresh(staff)
    return staff


def update_staff(
    db: Session,
    actor: User,
    hospital_id: int | None,
    staff_id: int,
    *,
    roles: list[str] | None = None,
    is_active: bool | None = None,
) -> User:
    hospital = get_hospital(db, hospital_id)
    staff = _managed_staff(db, hospital.id, staff_id)
    current = set(role_names(staff))
    if roles is None and is_active is None:
        raise HTTPException(400, "Choose new roles or an account status")

    changes: dict[str, dict] = {}
    if roles is not None:
        wanted = set(_check_grantable(roles, HOSPITAL_STAFF_ROLES))
        if staff.id == actor.id and RoleName.HOSPITAL_ADMIN.value in current - wanted:
            raise HTTPException(400, "You cannot remove your own hospital admin role")
        if wanted != current:
            staff.roles = [r for r in staff.roles if r.role in wanted] + [
                UserRole(role=role) for role in sorted(wanted - current)
            ]
            changes["roles"] = {"from": sorted(current), "to": sorted(wanted)}
    if is_active is not None and is_active != staff.is_active:
        if staff.id == actor.id:
            raise HTTPException(400, "You cannot deactivate your own account")
        staff.is_active = is_active
        changes["is_active"] = {"from": not is_active, "to": is_active}

    if changes:
        action = "staff.update"
        if set(changes) == {"is_active"}:
            action = "staff.activate" if is_active else "staff.deactivate"
        log_action(
            db,
            actor_id=actor.id,
            action=action,
            entity_type="user",
            entity_id=staff.id,
            meta={"name": staff.full_name, **changes},
            hospital_id=hospital.id,
        )
    db.commit()
    db.refresh(staff)
    return staff
