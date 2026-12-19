from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from app.models.enums import (
    CardBrand,
    ChargeCategory,
    FolioEntryType,
    GuestDocumentType,
    GuestRegistrationSource,
    HousekeepingStatus,
    PaymentMethod,
    ReservationSource,
    ReservationStatus,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)


class PMSError(Exception):
    """Base error for all PMSAdapter operations."""


class PMSNotFoundError(PMSError):
    """Raised when a room, reservation, or ticket does not exist in the caller's property."""


class PMSConflictError(PMSError):
    """Raised when an operation violates room availability, status, or booking invariants."""


class PMSUpgradeApprovalRequiredError(PMSError):
    """Raised when a room move upgrades category without manager approval."""


@dataclass(frozen=True, slots=True)
class ReservationDTO:
    id: UUID
    property_id: UUID
    guest_name: str
    guest_email: str | None
    guest_phone: str | None
    adults: int
    children: int
    room_id: UUID | None
    room_number: str | None
    check_in: date
    check_out: date
    nights: int
    source: ReservationSource
    partner_name: str | None
    rate_plan: str
    nightly_rate: Decimal
    city_tax_per_night: Decimal
    total_charges: Decimal
    total_paid: Decimal
    balance_due: Decimal
    notes: str | None
    status: ReservationStatus
    created_at: datetime


@dataclass(frozen=True, slots=True)
class RoomDTO:
    id: UUID
    property_id: UUID
    number: str
    floor: int
    category: RoomCategory
    housekeeping_status: HousekeepingStatus
    base_rate: Decimal
    is_occupied: bool
    active_reservation: ReservationDTO | None
    open_ticket_count: int


@dataclass(frozen=True, slots=True)
class TicketDTO:
    id: UUID
    property_id: UUID
    room_id: UUID
    room_number: str
    department: TicketDepartment
    priority: TicketPriority
    summary: str
    status: TicketStatus
    created_by: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class RoomMoveResult:
    reservation: ReservationDTO
    from_room_number: str | None
    to_room_number: str
    is_upgrade: bool
    housekeeping_ticket: TicketDTO | None


@dataclass(frozen=True, slots=True)
class FolioTransactionDTO:
    id: UUID
    property_id: UUID
    reservation_id: UUID
    entry_type: FolioEntryType
    charge_category: ChargeCategory | None
    payment_method: PaymentMethod | None
    card_brand: CardBrand | None
    description: str
    amount: Decimal
    posted_by: UUID | None
    posted_at: datetime
    reverses_id: UUID | None = None
    reason: str | None = None
    # How much of this charge/payment line has already been reversed (stornato).
    reversed_amount: Decimal = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class ReservationFolioDTO:
    reservation: ReservationDTO
    entries: list[FolioTransactionDTO]


@dataclass(frozen=True, slots=True)
class FrontDeskTodayDTO:
    business_date: date
    total_rooms: int
    occupied_rooms: int
    available_clean_rooms: int
    occupancy_pct: float
    adr_today: Decimal
    revpar_today: Decimal
    expected_room_revenue_today: Decimal
    arrivals: list[ReservationDTO]
    in_house: list[ReservationDTO]
    departures: list[ReservationDTO]


@dataclass(frozen=True, slots=True)
class DailyOccupancyDTO:
    stay_date: date
    occupied_rooms: int
    total_rooms: int
    occupancy_pct: float
    room_revenue: Decimal


@dataclass(frozen=True, slots=True)
class OccupancyCalendarDTO:
    start_date: date
    days: int
    rooms: list[RoomDTO]
    reservations: list[ReservationDTO]
    daily_occupancy: list[DailyOccupancyDTO]


@dataclass(frozen=True, slots=True)
class PaymentMethodBreakdownDTO:
    method: PaymentMethod
    label: str
    transaction_count: int
    total_amount: Decimal


@dataclass(frozen=True, slots=True)
class CardBrandBreakdownDTO:
    brand: CardBrand
    label: str
    transaction_count: int
    total_amount: Decimal


@dataclass(frozen=True, slots=True)
class ChannelRevenueDTO:
    source: ReservationSource
    label: str
    reservation_count: int
    room_nights: int
    room_revenue: Decimal
    adr: Decimal


@dataclass(frozen=True, slots=True)
class RecentPaymentDTO:
    id: UUID
    reservation_id: UUID
    guest_name: str
    room_number: str | None
    payment_method: PaymentMethod
    card_brand: CardBrand | None
    description: str
    amount: Decimal
    posted_at: datetime


@dataclass(frozen=True, slots=True)
class RevenueSummaryDTO:
    period_days: int
    start_date: date
    end_date: date
    total_room_revenue: Decimal
    total_extras_revenue: Decimal
    total_city_tax: Decimal
    total_collected: Decimal
    open_balance: Decimal
    occupied_room_nights: int
    available_room_nights: int
    occupancy_pct: float
    adr: Decimal
    revpar: Decimal
    payments_by_method: list[PaymentMethodBreakdownDTO]
    card_brand_breakdown: list[CardBrandBreakdownDTO]
    revenue_by_source: list[ChannelRevenueDTO]
    recent_payments: list[RecentPaymentDTO]


@dataclass(frozen=True, slots=True)
class AmountByCategoryDTO:
    key: str
    label: str
    transaction_count: int
    total_amount: Decimal


@dataclass(frozen=True, slots=True)
class AuditFolioLineDTO:
    id: UUID
    reservation_id: UUID
    guest_name: str
    room_number: str | None
    entry_type: FolioEntryType
    description: str
    reason: str | None
    amount: Decimal
    posted_by_name: str | None
    posted_at: datetime


@dataclass(frozen=True, slots=True)
class NightAuditDTO:
    business_date: date
    is_closed: bool
    closed_at: datetime | None
    closed_by_name: str | None
    close_notes: str | None
    total_rooms: int
    occupied_rooms: int
    occupancy_pct: float
    in_house_count: int
    arrivals_expected: int
    arrivals_checked_in: int
    departures_expected: int
    departures_checked_out: int
    pending_arrivals: list[ReservationDTO]
    pending_departures: list[ReservationDTO]
    unpaid_departures: list[ReservationDTO]
    payments_by_method: list[AmountByCategoryDTO]
    charges_by_category: list[AmountByCategoryDTO]
    total_payments: Decimal
    total_charges: Decimal
    total_adjustments: Decimal
    adjustments: list[AuditFolioLineDTO]
    dirty_rooms: int
    open_tickets: int
    warnings: list[str]


@dataclass(frozen=True, slots=True)
class NightAuditCloseResult:
    audit: NightAuditDTO
    marked_no_show: list[ReservationDTO]


@dataclass(frozen=True, slots=True)
class CityTaxSuggestionDTO:
    """What the stay owes in tassa di soggiorno and what is still to be charged."""

    city: str | None
    rate: Decimal
    taxable_guests: int
    taxable_nights: int
    expected_total: Decimal
    already_charged: Decimal
    amount: Decimal
    description: str


@dataclass(frozen=True, slots=True)
class GuestRegistrationData:
    """Identity fields of one guest, as confirmed by the operator."""

    last_name: str
    first_name: str
    is_primary: bool = False
    sex: str | None = None
    birth_date: date | None = None
    birth_place: str | None = None
    birth_country: str | None = None
    citizenship: str | None = None
    document_type: GuestDocumentType | None = None
    document_number: str | None = None
    document_issuer: str | None = None
    document_expiry: date | None = None
    source: GuestRegistrationSource = GuestRegistrationSource.MANUAL


@dataclass(frozen=True, slots=True)
class GuestRegistrationDTO:
    id: UUID
    reservation_id: UUID
    data: GuestRegistrationData
    missing_fields: list[str]
    purge_after: date | None
    created_at: datetime


class PMSAdapter(Protocol):
    """Decoupled PMS abstraction (Mini-PMS built-in; Mews/Cloudbeds/Slope drop-in ready)."""

    async def list_rooms(
        self, property_id: UUID, *, as_of: date | None = None
    ) -> list[RoomDTO]: ...

    async def get_room_and_reservation(
        self,
        property_id: UUID,
        room_number: str,
    ) -> RoomDTO: ...

    async def find_available_rooms(
        self,
        property_id: UUID,
        *,
        check_in: date,
        check_out: date,
        category: RoomCategory | None = None,
        only_clean: bool = True,
        exclude_reservation_id: UUID | None = None,
    ) -> list[RoomDTO]: ...

    async def list_reservations(
        self,
        property_id: UUID,
        *,
        status: ReservationStatus | None = None,
        room_number: str | None = None,
    ) -> list[ReservationDTO]: ...

    async def get_front_desk_today(
        self,
        property_id: UUID,
        *,
        target_date: date | None = None,
    ) -> FrontDeskTodayDTO: ...

    async def get_occupancy_calendar(
        self,
        property_id: UUID,
        *,
        start_date: date | None = None,
        days: int = 14,
    ) -> OccupancyCalendarDTO: ...

    async def create_reservation(
        self,
        property_id: UUID,
        *,
        guest_name: str,
        check_in: date,
        check_out: date,
        room_number: str | None = None,
        room_id: UUID | None = None,
        guest_email: str | None = None,
        guest_phone: str | None = None,
        adults: int = 2,
        children: int = 0,
        source: ReservationSource = ReservationSource.DIRECT,
        partner_name: str | None = None,
        rate_plan: str = "BAR",
        nightly_rate: Decimal | None = None,
        city_tax_per_night: Decimal | None = None,
        notes: str | None = None,
        actor_user_id: UUID | None = None,
        auto_commit: bool = True,
    ) -> ReservationDTO: ...

    async def update_reservation(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        guest_name: str | None = None,
        guest_email: str | None = None,
        guest_phone: str | None = None,
        adults: int | None = None,
        children: int | None = None,
        room_number: str | None = None,
        check_in: date | None = None,
        check_out: date | None = None,
        source: ReservationSource | None = None,
        partner_name: str | None = None,
        rate_plan: str | None = None,
        nightly_rate: Decimal | None = None,
        notes: str | None = None,
        status: ReservationStatus | None = None,
        auto_commit: bool = True,
    ) -> ReservationDTO: ...

    async def check_in_reservation(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        actor_user_id: UUID,
        room_number: str | None = None,
        auto_commit: bool = True,
    ) -> ReservationDTO: ...

    async def check_out_reservation(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        actor_user_id: UUID,
        auto_commit: bool = True,
    ) -> ReservationDTO: ...

    async def get_reservation_folio(
        self,
        property_id: UUID,
        reservation_id: UUID,
    ) -> ReservationFolioDTO: ...

    async def post_folio_transaction(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        entry_type: FolioEntryType,
        amount: Decimal,
        description: str,
        charge_category: ChargeCategory | None = None,
        payment_method: PaymentMethod | None = None,
        card_brand: CardBrand | None = None,
        actor_user_id: UUID | None = None,
        auto_commit: bool = True,
    ) -> FolioTransactionDTO: ...

    async def post_folio_adjustment(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        reason: str,
        reverses_transaction_id: UUID | None = None,
        amount: Decimal | None = None,
        charge_category: ChargeCategory | None = None,
        actor_user_id: UUID | None = None,
        auto_commit: bool = True,
    ) -> FolioTransactionDTO:
        """Storno of one folio line (reverses_transaction_id) or a discount on a category."""
        ...

    async def get_night_audit(self, property_id: UUID, business_date: date) -> NightAuditDTO: ...

    async def close_business_day(
        self,
        property_id: UUID,
        business_date: date,
        *,
        actor_user_id: UUID,
        mark_no_shows: bool = True,
        notes: str | None = None,
        auto_commit: bool = True,
    ) -> NightAuditCloseResult: ...

    async def get_revenue_summary(
        self,
        property_id: UUID,
        *,
        days: int = 30,
        end_date: date | None = None,
    ) -> RevenueSummaryDTO: ...

    async def list_tickets(
        self,
        property_id: UUID,
        *,
        status: TicketStatus | None = None,
        department: TicketDepartment | None = None,
    ) -> list[TicketDTO]: ...

    async def move_guest_room(
        self,
        property_id: UUID,
        *,
        reservation_id: UUID,
        target_room_number: str,
        reason: str,
        actor_user_id: UUID,
        allow_upgrade: bool = False,
        auto_commit: bool = True,
    ) -> RoomMoveResult: ...

    async def create_service_ticket(
        self,
        property_id: UUID,
        *,
        room_number: str,
        department: TicketDepartment,
        summary: str,
        priority: TicketPriority = TicketPriority.NORMAL,
        created_by: UUID | None = None,
        auto_commit: bool = True,
    ) -> TicketDTO: ...

    async def update_room_housekeeping(
        self,
        property_id: UUID,
        *,
        room_id: UUID,
        status: HousekeepingStatus,
        auto_commit: bool = True,
    ) -> RoomDTO: ...

    async def update_ticket_status(
        self,
        property_id: UUID,
        *,
        ticket_id: UUID,
        status: TicketStatus,
        auto_commit: bool = True,
    ) -> TicketDTO: ...

    async def suggest_city_tax(
        self, property_id: UUID, reservation_id: UUID
    ) -> CityTaxSuggestionDTO: ...

    async def list_guest_registrations(
        self, property_id: UUID, reservation_id: UUID
    ) -> list[GuestRegistrationDTO]: ...

    async def save_guest_registration(
        self,
        property_id: UUID,
        reservation_id: UUID,
        data: GuestRegistrationData,
        *,
        actor_user_id: UUID,
        guest_id: UUID | None = None,
    ) -> GuestRegistrationDTO: ...

    async def delete_guest_registration(
        self,
        property_id: UUID,
        reservation_id: UUID,
        guest_id: UUID,
        *,
        actor_user_id: UUID,
    ) -> None: ...
