from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import PropertyContext, get_property_context
from app.models.enums import ReservationStatus, Role, TicketDepartment, TicketStatus, has_min_role
from app.schemas.pms import (
    AmountByCategoryResponse,
    AuditFolioLineResponse,
    CardBrandBreakdownResponse,
    ChannelRevenueResponse,
    CheckInRequest,
    CityTaxSuggestionResponse,
    DailyOccupancyResponse,
    FolioAdjustmentRequest,
    FolioTransactionCreateRequest,
    FolioTransactionResponse,
    FrontDeskTodayResponse,
    NightAuditCloseRequest,
    NightAuditCloseResponse,
    NightAuditResponse,
    OccupancyCalendarResponse,
    PaymentMethodBreakdownResponse,
    RecentPaymentResponse,
    ReservationCreateRequest,
    ReservationFolioResponse,
    ReservationResponse,
    ReservationUpdateRequest,
    RevenueSummaryResponse,
    RoomHousekeepingUpdateRequest,
    RoomResponse,
    ServiceTicketResponse,
    TicketStatusUpdateRequest,
)
from app.services.pms import (
    FolioTransactionDTO,
    NightAuditDTO,
    PMSAdapter,
    PMSConflictError,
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
        guest_email=dto.guest_email,
        guest_phone=dto.guest_phone,
        adults=dto.adults,
        children=dto.children,
        room_id=dto.room_id,
        room_number=dto.room_number,
        check_in=dto.check_in,
        check_out=dto.check_out,
        nights=dto.nights,
        source=dto.source,
        partner_name=dto.partner_name,
        rate_plan=dto.rate_plan,
        nightly_rate=dto.nightly_rate,
        city_tax_per_night=dto.city_tax_per_night,
        total_charges=dto.total_charges,
        total_paid=dto.total_paid,
        balance_due=dto.balance_due,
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


def _map_folio_entry(dto: FolioTransactionDTO) -> FolioTransactionResponse:
    return FolioTransactionResponse(
        id=dto.id,
        property_id=dto.property_id,
        reservation_id=dto.reservation_id,
        entry_type=dto.entry_type,
        charge_category=dto.charge_category,
        payment_method=dto.payment_method,
        card_brand=dto.card_brand,
        description=dto.description,
        amount=dto.amount,
        posted_by=dto.posted_by,
        posted_at=dto.posted_at,
        reverses_id=dto.reverses_id,
        reason=dto.reason,
        reversed_amount=dto.reversed_amount,
    )


def _map_night_audit(dto: NightAuditDTO) -> NightAuditResponse:
    return NightAuditResponse(
        business_date=dto.business_date,
        is_closed=dto.is_closed,
        closed_at=dto.closed_at,
        closed_by_name=dto.closed_by_name,
        close_notes=dto.close_notes,
        total_rooms=dto.total_rooms,
        occupied_rooms=dto.occupied_rooms,
        occupancy_pct=dto.occupancy_pct,
        in_house_count=dto.in_house_count,
        arrivals_expected=dto.arrivals_expected,
        arrivals_checked_in=dto.arrivals_checked_in,
        departures_expected=dto.departures_expected,
        departures_checked_out=dto.departures_checked_out,
        pending_arrivals=[_map_reservation(r) for r in dto.pending_arrivals],
        pending_departures=[_map_reservation(r) for r in dto.pending_departures],
        unpaid_departures=[_map_reservation(r) for r in dto.unpaid_departures],
        payments_by_method=[
            AmountByCategoryResponse(
                key=p.key,
                label=p.label,
                transaction_count=p.transaction_count,
                total_amount=p.total_amount,
            )
            for p in dto.payments_by_method
        ],
        charges_by_category=[
            AmountByCategoryResponse(
                key=c.key,
                label=c.label,
                transaction_count=c.transaction_count,
                total_amount=c.total_amount,
            )
            for c in dto.charges_by_category
        ],
        total_payments=dto.total_payments,
        total_charges=dto.total_charges,
        total_adjustments=dto.total_adjustments,
        adjustments=[
            AuditFolioLineResponse(
                id=a.id,
                reservation_id=a.reservation_id,
                guest_name=a.guest_name,
                room_number=a.room_number,
                entry_type=a.entry_type,
                description=a.description,
                reason=a.reason,
                amount=a.amount,
                posted_by_name=a.posted_by_name,
                posted_at=a.posted_at,
            )
            for a in dto.adjustments
        ],
        dirty_rooms=dto.dirty_rooms,
        open_tickets=dto.open_tickets,
        warnings=dto.warnings,
    )


@router.get("/rooms/", response_model=list[RoomResponse], operation_id="listPmsRooms")
async def list_pms_rooms(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> list[RoomResponse]:
    """List rooms with live occupancy, active guest reservation, and open ticket counts."""
    rooms = await pms.list_rooms(ctx.property_id)
    return [_map_room(r) for r in rooms]


@router.get(
    "/rooms/available", response_model=list[RoomResponse], operation_id="listAvailableRooms"
)
async def list_available_rooms(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    check_in: Annotated[date, Query()],
    check_out: Annotated[date, Query()],
    exclude_reservation_id: Annotated[UUID | None, Query()] = None,
    only_clean: Annotated[bool, Query()] = False,
) -> list[RoomResponse]:
    """Rooms free for the whole stay (out-of-order excluded). `exclude_reservation_id` ignores
    the booking being edited; `only_clean` keeps only rooms usable right now (clean, nobody
    still in house)."""
    try:
        rooms = await pms.find_available_rooms(
            ctx.property_id,
            check_in=check_in,
            check_out=check_out,
            only_clean=only_clean,
            exclude_reservation_id=exclude_reservation_id,
        )
    except PMSConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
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
    "/front-desk/today",
    response_model=FrontDeskTodayResponse,
    operation_id="getFrontDeskToday",
)
async def get_front_desk_today(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    target_date: date | None = None,
) -> FrontDeskTodayResponse:
    """Return daily Arrivals, In-House, Departures, and Occupancy/ADR/RevPAR KPIs."""
    dto = await pms.get_front_desk_today(ctx.property_id, target_date=target_date)
    return FrontDeskTodayResponse(
        business_date=dto.business_date,
        total_rooms=dto.total_rooms,
        occupied_rooms=dto.occupied_rooms,
        available_clean_rooms=dto.available_clean_rooms,
        occupancy_pct=dto.occupancy_pct,
        adr_today=dto.adr_today,
        revpar_today=dto.revpar_today,
        expected_room_revenue_today=dto.expected_room_revenue_today,
        arrivals=[_map_reservation(r) for r in dto.arrivals],
        in_house=[_map_reservation(r) for r in dto.in_house],
        departures=[_map_reservation(r) for r in dto.departures],
    )


@router.get(
    "/calendar",
    response_model=OccupancyCalendarResponse,
    operation_id="getOccupancyCalendar",
)
async def get_occupancy_calendar(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    start_date: date | None = None,
    days: Annotated[int, Query(ge=1, le=31)] = 14,
) -> OccupancyCalendarResponse:
    """Return Tape Chart occupancy grid (rooms x dates + daily occupancy metrics)."""
    cal = await pms.get_occupancy_calendar(ctx.property_id, start_date=start_date, days=days)
    return OccupancyCalendarResponse(
        start_date=cal.start_date,
        days=cal.days,
        rooms=[_map_room(r) for r in cal.rooms],
        reservations=[_map_reservation(r) for r in cal.reservations],
        daily_occupancy=[
            DailyOccupancyResponse(
                stay_date=d.stay_date,
                occupied_rooms=d.occupied_rooms,
                total_rooms=d.total_rooms,
                occupancy_pct=d.occupancy_pct,
                room_revenue=d.room_revenue,
            )
            for d in cal.daily_occupancy
        ],
    )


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


@router.post(
    "/reservations/",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="createReservation",
)
async def create_reservation(
    body: ReservationCreateRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> ReservationResponse:
    """Create a reservation and post initial room & city-tax charges to its folio."""
    try:
        dto = await pms.create_reservation(
            ctx.property_id,
            guest_name=body.guest_name,
            check_in=body.check_in,
            check_out=body.check_out,
            room_number=body.room_number,
            room_id=body.room_id,
            guest_email=body.guest_email,
            guest_phone=body.guest_phone,
            adults=body.adults,
            children=body.children,
            source=body.source,
            partner_name=body.partner_name,
            rate_plan=body.rate_plan,
            nightly_rate=body.nightly_rate,
            city_tax_per_night=body.city_tax_per_night,
            notes=body.notes,
            actor_user_id=ctx.user.id,
        )
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PMSConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _map_reservation(dto)


@router.patch(
    "/reservations/{reservation_id}",
    response_model=ReservationResponse,
    operation_id="updateReservation",
)
async def update_reservation(
    reservation_id: UUID,
    body: ReservationUpdateRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> ReservationResponse:
    """Update guest info, room assignment, dates, nightly rate, or status."""
    try:
        dto = await pms.update_reservation(
            ctx.property_id,
            reservation_id,
            guest_name=body.guest_name,
            guest_email=body.guest_email,
            guest_phone=body.guest_phone,
            adults=body.adults,
            children=body.children,
            room_number=body.room_number,
            check_in=body.check_in,
            check_out=body.check_out,
            source=body.source,
            partner_name=body.partner_name,
            rate_plan=body.rate_plan,
            nightly_rate=body.nightly_rate,
            notes=body.notes,
            status=body.status,
        )
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PMSConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _map_reservation(dto)


@router.post(
    "/reservations/{reservation_id}/check-in",
    response_model=ReservationResponse,
    operation_id="checkInReservation",
)
async def check_in_reservation(
    reservation_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    body: CheckInRequest | None = None,
) -> ReservationResponse:
    """Check in a confirmed guest (requires clean assigned room)."""
    try:
        dto = await pms.check_in_reservation(
            ctx.property_id,
            reservation_id,
            actor_user_id=ctx.user.id,
            room_number=body.room_number if body else None,
        )
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PMSConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _map_reservation(dto)


@router.post(
    "/reservations/{reservation_id}/check-out",
    response_model=ReservationResponse,
    operation_id="checkOutReservation",
)
async def check_out_reservation(
    reservation_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> ReservationResponse:
    """Check out an in-house guest, mark room dirty, and open Housekeeping ticket."""
    try:
        dto = await pms.check_out_reservation(
            ctx.property_id,
            reservation_id,
            actor_user_id=ctx.user.id,
        )
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PMSConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _map_reservation(dto)


@router.get(
    "/reservations/{reservation_id}/folio",
    response_model=ReservationFolioResponse,
    operation_id="getReservationFolio",
)
async def get_reservation_folio(
    reservation_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> ReservationFolioResponse:
    """Retrieve a reservation's guest bill (charges, payments, and balance due)."""
    try:
        folio = await pms.get_reservation_folio(ctx.property_id, reservation_id)
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ReservationFolioResponse(
        reservation=_map_reservation(folio.reservation),
        entries=[_map_folio_entry(e) for e in folio.entries],
    )


@router.get(
    "/reservations/{reservation_id}/city-tax",
    response_model=CityTaxSuggestionResponse,
    operation_id="suggestCityTax",
)
async def suggest_city_tax(
    reservation_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> CityTaxSuggestionResponse:
    """Tassa di soggiorno still to charge on this stay, by the hotel's Comune rules."""
    try:
        s = await pms.suggest_city_tax(ctx.property_id, reservation_id)
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return CityTaxSuggestionResponse(
        city=s.city,
        rate=s.rate,
        taxable_guests=s.taxable_guests,
        taxable_nights=s.taxable_nights,
        expected_total=s.expected_total,
        already_charged=s.already_charged,
        amount=s.amount,
        description=s.description,
    )


@router.post(
    "/reservations/{reservation_id}/folio",
    response_model=FolioTransactionResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="postFolioTransaction",
)
async def post_folio_transaction(
    reservation_id: UUID,
    body: FolioTransactionCreateRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> FolioTransactionResponse:
    """Post a charge (minibar, F&B, etc.) or payment (cash, Visa/MC/Amex/PagoBANCOMAT, etc.)."""
    try:
        entry = await pms.post_folio_transaction(
            ctx.property_id,
            reservation_id,
            entry_type=body.entry_type,
            amount=body.amount,
            description=body.description,
            charge_category=body.charge_category,
            payment_method=body.payment_method,
            card_brand=body.card_brand,
            actor_user_id=ctx.user.id,
        )
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PMSConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _map_folio_entry(entry)


@router.post(
    "/reservations/{reservation_id}/folio/adjustments",
    response_model=FolioTransactionResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="postFolioAdjustment",
)
async def post_folio_adjustment(
    reservation_id: UUID,
    body: FolioAdjustmentRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> FolioTransactionResponse:
    """Storno of a folio line (charge or payment) or a discount on a charge category.

    Reversing a specific line (an input error) is open to every role; a free discount not
    tied to a line requires Back Office or Manager.
    """
    if body.reverses_transaction_id is None and not has_min_role(ctx.role, Role.BACK_OFFICE):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Gli sconti li può fare solo il Back Office o la Direzione.",
        )
    try:
        entry = await pms.post_folio_adjustment(
            ctx.property_id,
            reservation_id,
            reason=body.reason,
            reverses_transaction_id=body.reverses_transaction_id,
            amount=body.amount,
            charge_category=body.charge_category,
            actor_user_id=ctx.user.id,
        )
    except PMSNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PMSConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _map_folio_entry(entry)


@router.get(
    "/night-audit",
    response_model=NightAuditResponse,
    operation_id="getNightAudit",
)
async def get_night_audit(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    business_date: date | None = None,
) -> NightAuditResponse:
    """End-of-day report: pending arrivals/departures, cash-up by method, storni, open bills."""
    dto = await pms.get_night_audit(ctx.property_id, business_date or date.today())
    return _map_night_audit(dto)


@router.post(
    "/night-audit/close",
    response_model=NightAuditCloseResponse,
    operation_id="closeBusinessDay",
)
async def close_business_day(
    body: NightAuditCloseRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> NightAuditCloseResponse:
    """Close the business day (chiusura giornata), optionally marking missing arrivals no show."""
    try:
        result = await pms.close_business_day(
            ctx.property_id,
            body.business_date,
            actor_user_id=ctx.user.id,
            mark_no_shows=body.mark_no_shows,
            notes=body.notes,
        )
    except PMSConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return NightAuditCloseResponse(
        audit=_map_night_audit(result.audit),
        marked_no_show=[_map_reservation(r) for r in result.marked_no_show],
    )


@router.get(
    "/revenue/summary",
    response_model=RevenueSummaryResponse,
    operation_id="getRevenueSummary",
)
async def get_revenue_summary(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> RevenueSummaryResponse:
    """Return Revenue, ADR, RevPAR, Cash vs Card/Brand breakdown, and Channel mix."""
    summary = await pms.get_revenue_summary(ctx.property_id, days=days)
    return RevenueSummaryResponse(
        period_days=summary.period_days,
        start_date=summary.start_date,
        end_date=summary.end_date,
        total_room_revenue=summary.total_room_revenue,
        total_extras_revenue=summary.total_extras_revenue,
        total_city_tax=summary.total_city_tax,
        total_collected=summary.total_collected,
        open_balance=summary.open_balance,
        occupied_room_nights=summary.occupied_room_nights,
        available_room_nights=summary.available_room_nights,
        occupancy_pct=summary.occupancy_pct,
        adr=summary.adr,
        revpar=summary.revpar,
        payments_by_method=[
            PaymentMethodBreakdownResponse(
                method=p.method,
                label=p.label,
                transaction_count=p.transaction_count,
                total_amount=p.total_amount,
            )
            for p in summary.payments_by_method
        ],
        card_brand_breakdown=[
            CardBrandBreakdownResponse(
                brand=b.brand,
                label=b.label,
                transaction_count=b.transaction_count,
                total_amount=b.total_amount,
            )
            for b in summary.card_brand_breakdown
        ],
        revenue_by_source=[
            ChannelRevenueResponse(
                source=c.source,
                label=c.label,
                reservation_count=c.reservation_count,
                room_nights=c.room_nights,
                room_revenue=c.room_revenue,
                adr=c.adr,
            )
            for c in summary.revenue_by_source
        ],
        recent_payments=[
            RecentPaymentResponse(
                id=rp.id,
                reservation_id=rp.reservation_id,
                guest_name=rp.guest_name,
                room_number=rp.room_number,
                payment_method=rp.payment_method,
                card_brand=rp.card_brand,
                description=rp.description,
                amount=rp.amount,
                posted_at=rp.posted_at,
            )
            for rp in summary.recent_payments
        ],
    )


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
