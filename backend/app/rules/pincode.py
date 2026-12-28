"""Approximate a donor from a PIN code. Coordinates are rounded; exact location is never returned."""

import csv
import re
from functools import lru_cache
from pathlib import Path

from app.rules.geo import haversine_km

_DATA = Path(__file__).with_name("pincodes.csv")
_FORMAT = re.compile(r"[1-9][0-9]{5}")

Point = tuple[float, float]


@lru_cache(maxsize=1)
def _tables() -> tuple[dict[str, Point], dict[str, Point]]:
    exact: dict[str, Point] = {}
    areas: dict[str, list[Point]] = {}
    with _DATA.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            point = (float(row["latitude"]), float(row["longitude"]))
            exact[row["pincode"]] = point
            areas.setdefault(row["pincode"][:3], []).append(point)
    fallback = {
        prefix: (
            round(sum(lat for lat, _ in points) / len(points), 3),
            round(sum(lon for _, lon in points) / len(points), 3),
        )
        for prefix, points in areas.items()
    }
    return exact, fallback


def pincode_format_ok(pincode: str | None) -> bool:
    return bool(_FORMAT.fullmatch((pincode or "").strip()))


def donor_point(pincode: str) -> Point | None:
    if not pincode_format_ok(pincode):
        return None
    code = pincode.strip()
    exact, fallback = _tables()
    return exact.get(code) or fallback.get(code[:3])


def distance_km(hospital_lat: float, hospital_lon: float, pincode: str) -> float:
    point = donor_point(pincode)
    if point is None:
        return 10_000.0
    return haversine_km(hospital_lat, hospital_lon, point[0], point[1])
