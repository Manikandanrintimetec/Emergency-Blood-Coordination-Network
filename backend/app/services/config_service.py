from sqlalchemy.orm import Session

from app.models import Hospital, NetworkConfig
from app.rules.matching import stock_fresh_enough


def get_or_create_config(db: Session) -> NetworkConfig:
    cfg = db.query(NetworkConfig).first()
    if not cfg:
        cfg = NetworkConfig()
        db.add(cfg)
        db.flush()
    return cfg


def hospital_stock_is_fresh(db: Session, hospital_id: int) -> bool:
    """True when this hospital's stock was confirmed inside the configured exclude window."""
    hospital = db.get(Hospital, hospital_id)
    if hospital is None:
        return False
    return stock_fresh_enough(hospital, get_or_create_config(db))


def radius_ladder(cfg: NetworkConfig) -> list[int]:
    """Search steps, never beyond the configured maximum radius."""
    steps = [int(x.strip()) for x in cfg.radius_ladder_km.split(",") if x.strip()]
    limit = cfg.max_radius_km
    if not limit or not any(step > limit for step in steps):
        return steps
    capped = [step for step in steps if step <= limit]
    if not capped or capped[-1] < limit:
        capped.append(limit)
    return capped
