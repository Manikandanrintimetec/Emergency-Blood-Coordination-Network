"""Exact matching by default. Compatible red-cell groups are used only after an officer enables substitution."""

from app.core.enums import Component

# Donor groups whose red cells a recipient of each group can receive.
_RED_CELL_DONORS: dict[str, tuple[str, ...]] = {
    "O-": ("O-",),
    "O+": ("O-", "O+"),
    "A-": ("O-", "A-"),
    "A+": ("O-", "O+", "A-", "A+"),
    "B-": ("O-", "B-"),
    "B+": ("O-", "O+", "B-", "B+"),
    "AB-": ("O-", "A-", "B-", "AB-"),
    "AB+": ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"),
}

_SUBSTITUTABLE = {Component.RED_CELLS.value, Component.WHOLE_BLOOD.value}


def substitution_supported(component: str) -> bool:
    return component in _SUBSTITUTABLE


def allowed_groups(blood_group: str, component: str, substitution_enabled: bool) -> list[str]:
    """Exact group first. Compatible groups follow only when substitution is on and the component allows it."""
    if not substitution_enabled or not substitution_supported(component):
        return [blood_group]
    compatible = [group for group in _RED_CELL_DONORS.get(blood_group, (blood_group,)) if group != blood_group]
    return [blood_group, *compatible]


def unit_matches(request_group: str, request_component: str, unit_group: str, unit_component: str, substitution_enabled: bool) -> bool:
    if request_component != unit_component:
        return False
    return unit_group in allowed_groups(request_group, request_component, substitution_enabled)
