from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import PropertyContext, get_property_context
from app.models.enums import ReservationStatus, TicketDepartment, TicketStatus
from app.schemas.pms import (
    ReservationResponse,
    RoomHousekeepingUpdateRequest,
    RoomResponse,
    ServiceTicketResponse,
    TicketStatusUpdateRequest,
)
from app.services.pms import (
    PMSAdapter,
    PMSNotFoundError,
    ReservationDTO,
    RoomDTO,
    TicketDTO,
    get_pms_adapter,
)

router = APIRouter(prefix="/properties/{property_id}/pms", tags=["pms"])


def _map_reservation(dto: ReservationDTO) -> ReservationResponse:
    return ReservationResponse(
        id=dto.id,
        property_id=dto.property_id,
        guest_name=dto.guest_name,
        room_id=dto.room_id,
        room_number=dto.room_number,
        check_in=dto.check_in,
        check_out=dto.check_out,
        source=dto.source,
        partner_name=dto.partner_name,
        rate_plan=dto.rate_plan,
        notes=dto.notes,
        status=dto.status,
        created_at=dto.created_at,
    )


def _map_room(dto: RoomDTO) -> RoomResponse:
    return RoomResponse(
        id=dto.id,
        property_id=dto.property_id,
        number=dto.number,
        floor=dto.floor,
        category=dto.category,
        housekeeping_status=dto.housekeeping_status,
        base_rate=dto.base_rate,
        is_occupied=dto.is_occupied,
        active_reservation=(
            _map_reservation(dto.active_reservation) if dto.active_reservation else None
        ),
        open_ticket_count=dto.open_ticket_count,
    )


def _map_ticket(dto: TicketDTO) -> ServiceTicketResponse:
    return ServiceTicketResponse(
        id=dto.id,
        property_id=dto.property_id,
        room_id=dto.room_id,
        room_number=dto.room_number,
        department=dto.department,
        priority=dto.priority,
        summary=dto.summary,
        status=dto.status,
        created_by=dto.created_by,
        created_at=dto.created_at,
    )


@router.get("/rooms/", response_model=list[RoomResponse], operation_id="listPmsRooms")
async def list_pms_rooms(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> list[RoomResponse]:
    """List rooms with live occupancy, active guest reservation, and open ticket counts."""
    rooms = await pms.list_rooms(ctx.property_id)
    return [_map_room(r) for r in rooms]


@router.get("/rooms/{room_number}", response_model=RoomResponse, operation_id="getPmsRoom")
async def get_pms_room(
    room_number: str,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> RoomResponse:
    """Get a single room's status and current reservation (cross-property -> 404)."""
    try:
        room = await pms.get_room_and_reservation(ctx.property_id, room_number)
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _map_room(room)


@router.patch(
    "/rooms/{room_id}/housekeeping",
    response_model=RoomResponse,
    operation_id="updateRoomHousekeeping",
)
async def update_room_housekeeping(
    room_id: UUID,
    body: RoomHousekeepingUpdateRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> RoomResponse:
    """Update a room's housekeeping status (clean, dirty, inspecting, out_of_order)."""
    try:
        room = await pms.update_room_housekeeping(
            ctx.property_id,
            room_id=room_id,
            status=body.housekeeping_status,
        )
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _map_room(room)


@router.get(
    "/reservations/",
    response_model=list[ReservationResponse],
    operation_id="listPmsReservations",
)
async def list_pms_reservations(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    reservation_status: Annotated[ReservationStatus | None, Query(alias="status")] = None,
    room_number: Annotated[str | None, Query(max_length=20)] = None,
) -> list[ReservationResponse]:
    """List reservations for this property."""
    reservations = await pms.list_reservations(
        ctx.property_id,
        status=reservation_status,
        room_number=room_number,
    )
    return [_map_reservation(r) for r in reservations]


@router.get(
    "/tickets/",
    response_model=list[ServiceTicketResponse],
    operation_id="listPmsTickets",
)
async def list_pms_tickets(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    ticket_status: Annotated[TicketStatus | None, Query(alias="status")] = None,
    department: TicketDepartment | None = None,
) -> list[ServiceTicketResponse]:
    """List housekeeping and maintenance tickets for this property."""
    tickets = await pms.list_tickets(
        ctx.property_id,
        status=ticket_status,
        department=department,
    )
    return [_map_ticket(t) for t in tickets]


@router.patch(
    "/tickets/{ticket_id}",
    response_model=ServiceTicketResponse,
    operation_id="updatePmsTicketStatus",
)
async def update_pms_ticket_status(
    ticket_id: UUID,
    body: TicketStatusUpdateRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> ServiceTicketResponse:
    """Update a housekeeping/maintenance ticket status (open -> in_progress -> done)."""
    try:
        ticket = await pms.update_ticket_status(
            ctx.property_id,
            ticket_id=ticket_id,
            status=body.status,
        )
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _map_ticket(ticket)
