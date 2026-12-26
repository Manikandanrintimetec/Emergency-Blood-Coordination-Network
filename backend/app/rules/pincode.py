"""Approximate a donor from a PIN prefix. Coordinates are rounded; exact location is never returned."""

from app.rules.geo import haversine_km

# First 3 digits → rounded lat/long. Enough for MVP ranking, not a live location.
_PREFIX: dict[str, tuple[float, float]] = {
    "600": (13.08, 80.27),
    "601": (13.14, 80.03),
    "602": (13.10, 79.90),
    "603": (12.68, 79.98),
    "560": (12.97, 77.59),
    "500": (17.39, 78.49),
    "400": (19.08, 72.88),
    "110": (28.61, 77.21),
    "700": (22.57, 88.36),
    "411": (18.52, 73.86),
}


def donor_point(pincode: str) -> tuple[float, float] | None:
    digits = "".join(ch for ch in (pincode or "") if ch.isdigit())
    if len(digits) < 3:
        return None
    hit = _PREFIX.get(digits[:3])
    if not hit:
        return None
    return round(hit[0], 2), round(hit[1], 2)


def distance_km(hospital_lat: float, hospital_lon: float, pincode: str) -> float:
    point = donor_point(pincode)
    if point is None:
        return 10_000.0
    return haversine_km(hospital_lat, hospital_lon, point[0], point[1])
