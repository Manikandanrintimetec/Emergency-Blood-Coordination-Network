from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models import NetworkConfig
from app.notifications.masking import mask_contact
from app.rules.donor_rules import donor_outreach_allowed
from app.rules.holds import hold_minutes


@pytest.mark.parametrize(
    "priority, expected",
    [("critical", 20), ("urgent", 45), ("normal", 240)],
)
def test_hold_minutes_follow_priority(priority, expected):
    cfg = NetworkConfig(hold_critical_minutes=20, hold_urgent_minutes=45, hold_normal_minutes=240)
    assert hold_minutes(priority, cfg) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("sunita@example.com", "s***@example.com"),
        ("9876543210", "***210"),
        (None, "-"),
        ("", "-"),
    ],
)
def test_mask_contact_hides_most_of_the_value(value, expected):
    assert mask_contact(value) == expected


def _request(priority, hours_ahead, shortage=2):
    return SimpleNamespace(
        remaining_shortage=shortage,
        priority=priority,
        needed_by=datetime.now(timezone.utc) + timedelta(hours=hours_ahead),
    )


@pytest.mark.parametrize("priority", ["urgent", "normal"])
def test_donor_outreach_is_blocked_inside_the_72_hour_lead_time(priority):
    allowed, _reason = donor_outreach_allowed(_request(priority, hours_ahead=71), NetworkConfig(donor_lead_time_hours=72))
    assert allowed is False


def test_donor_outreach_is_allowed_with_72_hours_or_more_left():
    allowed, _reason = donor_outreach_allowed(_request("normal", hours_ahead=73), NetworkConfig(donor_lead_time_hours=72))
    assert allowed is True


def test_donor_outreach_is_never_allowed_for_critical():
    allowed, _reason = donor_outreach_allowed(_request("critical", hours_ahead=500), NetworkConfig(donor_lead_time_hours=72))
    assert allowed is False
