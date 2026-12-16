from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.models.enums import (
    HousekeepingStatus,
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
    room_id: UUID | None
    room_number: str | None
    check_in: date
    check_out: date
    source: ReservationSource
    partner_name: str | None
    rate_plan: str
    notes: str | None
    status: ReservationStatus
    created_at: datetime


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
