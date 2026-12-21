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
    return [int(x.strip()) for x in cfg.radius_ladder_km.split(",") if x.strip()]
