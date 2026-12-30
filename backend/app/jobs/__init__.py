from app.jobs.donor_invites import run_donor_invite_maintenance
from app.jobs.offer_timeouts import run_offer_timeouts
from app.jobs.pii_retention import run_pii_retention
from app.jobs.request_expiry import run_request_expiry
from app.jobs.reservation_expiry import run_reservation_expiry
from app.jobs.stock_freshness import run_stock_freshness_warnings
from app.jobs.unit_expiry import run_unit_expiry


def register_jobs(scheduler) -> None:
    scheduler.add_job(run_offer_timeouts, "interval", seconds=30, id="offer_timeouts", replace_existing=True)
    scheduler.add_job(
        run_reservation_expiry, "interval", seconds=60, id="reservation_expiry", replace_existing=True
    )
    scheduler.add_job(
        run_stock_freshness_warnings,
        "interval",
        minutes=30,
        id="stock_freshness",
        replace_existing=True,
    )
    scheduler.add_job(run_request_expiry, "interval", minutes=5, id="request_expiry", replace_existing=True)
    scheduler.add_job(run_unit_expiry, "interval", minutes=15, id="unit_expiry", replace_existing=True)
    scheduler.add_job(
        run_donor_invite_maintenance, "interval", minutes=15, id="donor_invites", replace_existing=True
    )
    scheduler.add_job(run_pii_retention, "interval", hours=24, id="pii_retention", replace_existing=True)


__all__ = [
    "register_jobs",
    "run_offer_timeouts",
    "run_reservation_expiry",
    "run_stock_freshness_warnings",
    "run_request_expiry",
    "run_unit_expiry",
    "run_donor_invite_maintenance",
    "run_pii_retention",
]
