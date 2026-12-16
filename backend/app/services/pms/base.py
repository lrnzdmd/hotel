from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from app.models.enums import (
    HousekeepingStatus,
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
    ) -> RoomDTO: ...

    async def update_ticket_status(
        self,
        property_id: UUID,
        *,
        ticket_id: UUID,
        status: TicketStatus,
    ) -> TicketDTO: ...
