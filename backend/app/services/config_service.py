from sqlalchemy.orm import Session

from app.models import NetworkConfig


def get_or_create_config(db: Session) -> NetworkConfig:
    cfg = db.query(NetworkConfig).first()
    if not cfg:
        cfg = NetworkConfig()
        db.add(cfg)
        db.flush()
    return cfg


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
