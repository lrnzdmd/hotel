from enum import StrEnum


class Role(StrEnum):
    FRONT_DESK = "front_desk"
    BACK_OFFICE = "back_office"
    MANAGER = "manager"


class DocumentCategory(StrEnum):
    SOP = "sop"
    NIGHT_AUDIT = "night_audit"
    EMERGENCY = "emergency"
    CONTRACT_TO = "contract_to"
    CONTRACT_CORPORATE = "contract_corporate"
    CONTRACT_MICE = "contract_mice"
    COMPLIANCE = "compliance"
    SUPPLIER = "supplier"


class DocumentStatus(StrEnum):
    PENDING = "pending"
    INDEXING = "indexing"
    READY = "ready"
    FAILED = "failed"


class RoomCategory(StrEnum):
    STANDARD = "standard"
    SUPERIOR = "superior"
    DELUXE = "deluxe"
    SUITE = "suite"


class HousekeepingStatus(StrEnum):
    CLEAN = "clean"
    DIRTY = "dirty"
    INSPECTING = "inspecting"
    OUT_OF_ORDER = "out_of_order"


class ReservationSource(StrEnum):
    DIRECT = "direct"
    OTA = "ota"
    TO = "to"
    CORPORATE = "corporate"
    MICE = "mice"


class ReservationStatus(StrEnum):
    CONFIRMED = "confirmed"
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class FolioEntryType(StrEnum):
    CHARGE = "charge"
    PAYMENT = "payment"
    # Storno / sconto: reduces the guest's charges (always a positive amount).
    ADJUSTMENT = "adjustment"
    # Storno of a payment line (refund / wrongly recorded payment): reduces what was paid.
    REFUND = "refund"


class ChargeCategory(StrEnum):
    ROOM = "room"
    BREAKFAST = "breakfast"
    FNB = "fnb"
    MINIBAR = "minibar"
    SPA = "spa"
    CITY_TAX = "city_tax"
    LATE_CHECKOUT = "late_checkout"
    OTHER = "other"


class PaymentMethod(StrEnum):
    CASH = "cash"
    CARD = "card"
    BANK_TRANSFER = "bank_transfer"
    AGENCY_VOUCHER = "agency_voucher"


class CardBrand(StrEnum):
    VISA = "visa"
    MASTERCARD = "mastercard"
    AMEX = "amex"
    PAGOBANCOMAT = "pagobancomat"
    OTHER = "other"


class TicketDepartment(StrEnum):
    HOUSEKEEPING = "housekeeping"
    MAINTENANCE = "maintenance"


class TicketPriority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class TicketStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    DONE = "done"


class GuestDocumentType(StrEnum):
    PASSPORT = "passport"
    ID_CARD = "id_card"
    DRIVING_LICENSE = "driving_license"
    RESIDENCE_PERMIT = "residence_permit"
    OTHER = "other"


class GuestRegistrationSource(StrEnum):
    SCAN = "scan"
    MANUAL = "manual"


class ChatMode(StrEnum):
    SOP = "sop"
    CONTRACTS = "contracts"
    ASSISTANT = "assistant"


class ChatRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class ActionType(StrEnum):
    MOVE_GUEST_ROOM = "move_guest_room"
    CREATE_TICKET = "create_ticket"
    REQUEST_UPGRADE_APPROVAL = "request_upgrade_approval"
    CHECK_IN = "check_in"
    CHECK_OUT = "check_out"
    CREATE_RESERVATION = "create_reservation"
    UPDATE_RESERVATION = "update_reservation"
    CANCEL_RESERVATION = "cancel_reservation"
    MARK_NO_SHOW = "mark_no_show"
    LATE_CHECKOUT = "late_checkout"
    POST_FOLIO_CHARGE = "post_folio_charge"
    RECORD_PAYMENT = "record_payment"
    UPDATE_HOUSEKEEPING = "update_housekeeping"
    UPDATE_TICKET_STATUS = "update_ticket_status"
    FOLIO_ADJUSTMENT = "folio_adjustment"
    CLOSE_BUSINESS_DAY = "close_business_day"


class ActionProposalStatus(StrEnum):
    PROPOSED = "proposed"
    PENDING_APPROVAL = "pending_approval"
    EXECUTED = "executed"
    REJECTED = "rejected"
    EXPIRED = "expired"


ROLE_RANK: dict[Role, int] = {
    Role.FRONT_DESK: 1,
    Role.BACK_OFFICE: 2,
    Role.MANAGER: 3,
}

ROOM_CATEGORY_RANK: dict[RoomCategory, int] = {
    RoomCategory.STANDARD: 1,
    RoomCategory.SUPERIOR: 2,
    RoomCategory.DELUXE: 3,
    RoomCategory.SUITE: 4,
}


def allowed_min_roles(user_role: Role) -> tuple[Role, ...]:
    """Return all document/resource min_role levels accessible to `user_role`.

    Used to build SQL-first WHERE clauses (e.g. `Document.min_role.in_(allowed_min_roles(role))`)
    so PostgreSQL filters out restricted rows BEFORE any retrieval or serialization.
    """
    rank = ROLE_RANK[user_role]
    return tuple(role for role, r in ROLE_RANK.items() if r <= rank)


def has_min_role(user_role: Role, required_role: Role) -> bool:
    return ROLE_RANK[user_role] >= ROLE_RANK[required_role]


def is_room_upgrade(current: RoomCategory, target: RoomCategory) -> bool:
    return ROOM_CATEGORY_RANK[target] > ROOM_CATEGORY_RANK[current]
