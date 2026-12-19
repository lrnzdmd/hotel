from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import (
    CardBrand,
    ChargeCategory,
    FolioEntryType,
    HousekeepingStatus,
    PaymentMethod,
    ReservationSource,
    ReservationStatus,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)


class ReservationResponse(BaseModel):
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


class ReservationCreateRequest(BaseModel):
    guest_name: str = Field(min_length=2, max_length=200)
    guest_email: str | None = Field(default=None, max_length=255)
    guest_phone: str | None = Field(default=None, max_length=50)
    adults: int = Field(default=2, ge=1, le=10)
    children: int = Field(default=0, ge=0, le=10)
    room_number: str | None = Field(default=None, max_length=20)
    room_id: UUID | None = None
    check_in: date
    check_out: date
    source: ReservationSource = ReservationSource.DIRECT
    partner_name: str | None = Field(default=None, max_length=200)
    rate_plan: str = Field(default="BAR", min_length=1, max_length=120)
    nightly_rate: Decimal | None = Field(default=None, ge=0)
    # Empty: the rate set in the hotel's settings for its Comune.
    city_tax_per_night: Decimal | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=1000)


class ReservationUpdateRequest(BaseModel):
    guest_name: str | None = Field(default=None, min_length=2, max_length=200)
    guest_email: str | None = Field(default=None, max_length=255)
    guest_phone: str | None = Field(default=None, max_length=50)
    adults: int | None = Field(default=None, ge=1, le=10)
    children: int | None = Field(default=None, ge=0, le=10)
    room_number: str | None = Field(default=None, max_length=20)
    check_in: date | None = None
    check_out: date | None = None
    source: ReservationSource | None = None
    partner_name: str | None = Field(default=None, max_length=200)
    rate_plan: str | None = Field(default=None, min_length=1, max_length=120)
    nightly_rate: Decimal | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=1000)
    status: ReservationStatus | None = None


class CheckInRequest(BaseModel):
    room_number: str | None = Field(default=None, max_length=20)


class RoomResponse(BaseModel):
    id: UUID
    property_id: UUID
    number: str
    floor: int
    category: RoomCategory
    housekeeping_status: HousekeepingStatus
    base_rate: Decimal
    is_occupied: bool
    active_reservation: ReservationResponse | None
    open_ticket_count: int


class ServiceTicketResponse(BaseModel):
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


class RoomHousekeepingUpdateRequest(BaseModel):
    housekeeping_status: HousekeepingStatus


class TicketStatusUpdateRequest(BaseModel):
    status: TicketStatus


class FolioTransactionResponse(BaseModel):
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
    reversed_amount: Decimal = Decimal("0.00")


class FolioTransactionCreateRequest(BaseModel):
    entry_type: FolioEntryType
    amount: Decimal = Field(gt=0)
    description: str = Field(min_length=2, max_length=300)
    charge_category: ChargeCategory | None = None
    payment_method: PaymentMethod | None = None
    card_brand: CardBrand | None = None


class ReservationFolioResponse(BaseModel):
    reservation: ReservationResponse
    entries: list[FolioTransactionResponse]


class FrontDeskTodayResponse(BaseModel):
    business_date: date
    total_rooms: int
    occupied_rooms: int
    available_clean_rooms: int
    occupancy_pct: float
    adr_today: Decimal
    revpar_today: Decimal
    expected_room_revenue_today: Decimal
    arrivals: list[ReservationResponse]
    in_house: list[ReservationResponse]
    departures: list[ReservationResponse]


class DailyOccupancyResponse(BaseModel):
    stay_date: date
    occupied_rooms: int
    total_rooms: int
    occupancy_pct: float
    room_revenue: Decimal


class OccupancyCalendarResponse(BaseModel):
    start_date: date
    days: int
    rooms: list[RoomResponse]
    reservations: list[ReservationResponse]
    daily_occupancy: list[DailyOccupancyResponse]


class PaymentMethodBreakdownResponse(BaseModel):
    method: PaymentMethod
    label: str
    transaction_count: int
    total_amount: Decimal


class CardBrandBreakdownResponse(BaseModel):
    brand: CardBrand
    label: str
    transaction_count: int
    total_amount: Decimal


class ChannelRevenueResponse(BaseModel):
    source: ReservationSource
    label: str
    reservation_count: int
    room_nights: int
    room_revenue: Decimal
    adr: Decimal


class RecentPaymentResponse(BaseModel):
    id: UUID
    reservation_id: UUID
    guest_name: str
    room_number: str | None
    payment_method: PaymentMethod
    card_brand: CardBrand | None
    description: str
    amount: Decimal
    posted_at: datetime


class RevenueSummaryResponse(BaseModel):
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
    payments_by_method: list[PaymentMethodBreakdownResponse]
    card_brand_breakdown: list[CardBrandBreakdownResponse]
    revenue_by_source: list[ChannelRevenueResponse]
    recent_payments: list[RecentPaymentResponse]


class FolioAdjustmentRequest(BaseModel):
    """Storno of one folio line (`reverses_transaction_id`) or a discount on a category."""

    reason: str = Field(min_length=3, max_length=300)
    reverses_transaction_id: UUID | None = None
    amount: Decimal | None = Field(default=None, gt=0)
    charge_category: ChargeCategory | None = None


class AmountByCategoryResponse(BaseModel):
    key: str
    label: str
    transaction_count: int
    total_amount: Decimal


class AuditFolioLineResponse(BaseModel):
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


class NightAuditResponse(BaseModel):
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
    pending_arrivals: list[ReservationResponse]
    pending_departures: list[ReservationResponse]
    unpaid_departures: list[ReservationResponse]
    payments_by_method: list[AmountByCategoryResponse]
    charges_by_category: list[AmountByCategoryResponse]
    total_payments: Decimal
    total_charges: Decimal
    total_adjustments: Decimal
    adjustments: list[AuditFolioLineResponse]
    dirty_rooms: int
    open_tickets: int
    warnings: list[str]


class NightAuditCloseRequest(BaseModel):
    business_date: date
    mark_no_shows: bool = True
    notes: str | None = Field(default=None, max_length=2000)


class NightAuditCloseResponse(BaseModel):
    audit: NightAuditResponse
    marked_no_show: list[ReservationResponse]


class CityTaxSuggestionResponse(BaseModel):
    city: str | None
    rate: Decimal
    taxable_guests: int
    taxable_nights: int
    expected_total: Decimal
    already_charged: Decimal
    amount: Decimal
    description: str
