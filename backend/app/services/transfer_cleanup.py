from app.core.enums import TransferStatus
from app.models import Reservation


def fail_pending_transfer(reservation: Reservation | None) -> None:
    """Close a not-yet-dispatched transfer when its reservation is released or expires."""
    if reservation is None:
        return
    transfer = reservation.transfer
    if transfer and transfer.status == TransferStatus.PENDING_DISPATCH.value:
        transfer.status = TransferStatus.FAILED.value
