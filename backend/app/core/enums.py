import enum


class RoleName(str, enum.Enum):
    BLOOD_BANK_OFFICER = "blood_bank_officer"
    MEDICAL_OFFICER = "medical_officer"
    HOSPITAL_ADMIN = "hospital_admin"
    PLATFORM_ADMIN = "platform_admin"
    DONOR = "donor"


class HospitalStatus(str, enum.Enum):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class BloodGroup(str, enum.Enum):
    A_POS = "A+"
    A_NEG = "A-"
    B_POS = "B+"
    B_NEG = "B-"
    AB_POS = "AB+"
    AB_NEG = "AB-"
    O_POS = "O+"
    O_NEG = "O-"


class Component(str, enum.Enum):
    RED_CELLS = "RED_CELLS"
    PLASMA = "PLASMA"
    PLATELETS = "PLATELETS"
    WHOLE_BLOOD = "WHOLE_BLOOD"


class UnitStatus(str, enum.Enum):
    AVAILABLE = "Available"
    RESERVED = "Reserved"
    DISPATCHED = "Dispatched"
    RECEIVED = "Received"
    USED = "Used"
    QUARANTINED = "Quarantined"
    UNAVAILABLE = "Unavailable"
    EXPIRED = "Expired"
    DISCARDED = "Discarded"
    CROSSMATCH_FAILED = "Crossmatch Failed"
    RETURNED = "Returned"


class Priority(str, enum.Enum):
    CRITICAL = "critical"
    URGENT = "urgent"
    NORMAL = "normal"


class RequestStatus(str, enum.Enum):
    PENDING_VERIFICATION = "Pending verification"
    SEARCHING = "Searching"
    PARTIALLY_FULFILLED = "Partially fulfilled"
    DONOR_OUTREACH = "Donor outreach"
    AWAITING_DONOR_UNITS = "Awaiting donor units"
    FULLY_ALLOCATED = "Fully allocated"
    AWAITING_CLINICAL_RELEASE = "Awaiting clinical release"
    DISPATCHED = "Dispatched"
    RECEIVED = "Received"
    CLOSED = "Closed"
    CANCELLED = "Cancelled"
    REJECTED = "Rejected"
    EXPIRED = "Expired"


class OfferStatus(str, enum.Enum):
    OPEN = "Open"
    ACCEPTED = "Accepted"
    REJECTED = "Rejected"
    EXPIRED = "Expired"
    CANCELLED = "Cancelled"


class ReservationStatus(str, enum.Enum):
    ACTIVE = "Active"
    COMMITTED = "Committed"
    RELEASED = "Released"
    EXPIRED = "Expired"


class TransferStatus(str, enum.Enum):
    PENDING_DISPATCH = "Pending dispatch"
    DISPATCHED = "Dispatched"
    RECEIVED = "Received"
    FAILED = "Failed"


class DonorAlertStatus(str, enum.Enum):
    INVITED = "Invited"
    ACCEPTED = "Accepted"
    DECLINED = "Declined"
    EXPIRED = "Expired"


class AppointmentStatus(str, enum.Enum):
    BOOKED = "Booked"
    CHECKED_IN = "Checked in"
    COMPLETED = "Completed"
    NO_SHOW = "No-show"
    CANCELLED = "Cancelled"


class ScreeningDecision(str, enum.Enum):
    ELIGIBLE = "eligible"
    TEMPORARY_DEFERRAL = "temporary_deferral"
    PERMANENT_DEFERRAL = "permanent_deferral"
