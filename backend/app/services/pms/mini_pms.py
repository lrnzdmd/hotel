from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.copilot import AuditEvent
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
    is_room_upgrade,
)
from app.models.pms import FolioTransaction, NightAudit, Reservation, Room, ServiceTicket
from app.models.property import Property
from app.services.city_tax import CityTaxPolicy
from app.services.pms.base import (
    AmountByCategoryDTO,
    AuditFolioLineDTO,
    CardBrandBreakdownDTO,
    ChannelRevenueDTO,
    CityTaxSuggestionDTO,
    DailyOccupancyDTO,
    FolioTransactionDTO,
    FrontDeskTodayDTO,
    NightAuditCloseResult,
    NightAuditDTO,
    OccupancyCalendarDTO,
    PaymentMethodBreakdownDTO,
    PMSConflictError,
    PMSNotFoundError,
    PMSUpgradeApprovalRequiredError,
    RecentPaymentDTO,
    ReservationDTO,
    ReservationFolioDTO,
    RevenueSummaryDTO,
    RoomDTO,
    RoomMoveResult,
    TicketDTO,
)
from app.services.pms.guest_registry import GuestRegistryMixin

ACTIVE_RESERVATION_STATUSES = (
    ReservationStatus.CHECKED_IN.value,
    ReservationStatus.CONFIRMED.value,
)
NON_CANCELLED_STATUSES = (
    ReservationStatus.CONFIRMED.value,
    ReservationStatus.CHECKED_IN.value,
    ReservationStatus.CHECKED_OUT.value,
)

PAYMENT_METHOD_LABELS: dict[PaymentMethod, str] = {
    PaymentMethod.CASH: "Contanti",
    PaymentMethod.CARD: "Carta POS",
    PaymentMethod.BANK_TRANSFER: "Bonifico",
    PaymentMethod.AGENCY_VOUCHER: "Voucher TO / Azienda",
}

CARD_BRAND_LABELS: dict[CardBrand, str] = {
    CardBrand.VISA: "Visa",
    CardBrand.MASTERCARD: "Mastercard",
    CardBrand.AMEX: "American Express",
    CardBrand.PAGOBANCOMAT: "PagoBANCOMAT",
    CardBrand.OTHER: "Altra Carta",
}

CHARGE_CATEGORY_LABELS: dict[ChargeCategory, str] = {
    ChargeCategory.ROOM: "Camera",
    ChargeCategory.BREAKFAST: "Colazione",
    ChargeCategory.FNB: "Bar / Ristorante",
    ChargeCategory.MINIBAR: "Minibar",
    ChargeCategory.SPA: "Spa",
    ChargeCategory.CITY_TAX: "Tassa di soggiorno",
    ChargeCategory.LATE_CHECKOUT: "Late check-out",
    ChargeCategory.OTHER: "Altro",
}

CHANNEL_LABELS: dict[ReservationSource, str] = {
    ReservationSource.DIRECT: "Diretto",
    ReservationSource.OTA: "OTA",
    ReservationSource.TO: "Tour Operator",
    ReservationSource.CORPORATE: "Corporate",
    ReservationSource.MICE: "MICE / Gruppi",
}


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"))


def _net_charges_expr() -> ColumnElement[Any]:
    """SUM of charges minus storni/sconti (adjustments)."""
    return func.coalesce(
        func.sum(
            case(
                (
                    FolioTransaction.entry_type == FolioEntryType.CHARGE.value,
                    FolioTransaction.amount,
                ),
                (
                    FolioTransaction.entry_type == FolioEntryType.ADJUSTMENT.value,
                    -FolioTransaction.amount,
                ),
                else_=0,
            )
        ),
        0,
    )


def _net_paid_expr() -> ColumnElement[Any]:
    """SUM of payments minus refunds (storni di pagamento)."""
    return func.coalesce(
        func.sum(
            case(
                (
                    FolioTransaction.entry_type == FolioEntryType.PAYMENT.value,
                    FolioTransaction.amount,
                ),
                (
                    FolioTransaction.entry_type == FolioEntryType.REFUND.value,
                    -FolioTransaction.amount,
                ),
                else_=0,
            )
        ),
        0,
    )


def _net_folio_totals(entries: Iterable[FolioTransaction]) -> tuple[Decimal, Decimal]:
    charges = Decimal("0.00")
    paid = Decimal("0.00")
    for e in entries:
        if e.entry_type == FolioEntryType.CHARGE.value:
            charges += e.amount
        elif e.entry_type == FolioEntryType.ADJUSTMENT.value:
            charges -= e.amount
        elif e.entry_type == FolioEntryType.PAYMENT.value:
            paid += e.amount
        elif e.entry_type == FolioEntryType.REFUND.value:
            paid -= e.amount
    return _q2(charges), _q2(paid)


def _to_reservation_dto(
    res: Reservation,
    room_number: str | None,
    folio_totals: tuple[Decimal, Decimal] | None = None,
) -> ReservationDTO:
    nights = max(1, (res.check_out - res.check_in).days)
    if folio_totals is not None:
        charges, paid = folio_totals
    else:
        charges = _q2(res.nightly_rate * nights)
        paid = Decimal("0.00")
    balance = _q2(charges - paid)
    return ReservationDTO(
        id=res.id,
        property_id=res.property_id,
        guest_name=res.guest_name,
        guest_email=res.guest_email,
        guest_phone=res.guest_phone,
        adults=res.adults,
        children=res.children,
        room_id=res.room_id,
        room_number=room_number,
        check_in=res.check_in,
        check_out=res.check_out,
        nights=nights,
        source=ReservationSource(res.source),
        partner_name=res.partner_name,
        rate_plan=res.rate_plan,
        nightly_rate=_q2(res.nightly_rate),
        city_tax_per_night=_q2(res.city_tax_per_night),
        total_charges=_q2(charges),
        total_paid=_q2(paid),
        balance_due=balance,
        notes=res.notes,
        status=ReservationStatus(res.status),
        created_at=res.created_at,
    )


def _to_folio_dto(
    entry: FolioTransaction, reversed_amount: Decimal = Decimal("0.00")
) -> FolioTransactionDTO:
    return FolioTransactionDTO(
        id=entry.id,
        property_id=entry.property_id,
        reservation_id=entry.reservation_id,
        entry_type=FolioEntryType(entry.entry_type),
        charge_category=(ChargeCategory(entry.charge_category) if entry.charge_category else None),
        payment_method=PaymentMethod(entry.payment_method) if entry.payment_method else None,
        card_brand=CardBrand(entry.card_brand) if entry.card_brand else None,
        description=entry.description,
        amount=_q2(entry.amount),
        posted_by=entry.posted_by,
        posted_at=entry.posted_at,
        reverses_id=entry.reverses_id,
        reason=entry.reason,
        reversed_amount=_q2(reversed_amount),
    )


def _to_ticket_dto(ticket: ServiceTicket, room_number: str) -> TicketDTO:
    return TicketDTO(
        id=ticket.id,
        property_id=ticket.property_id,
        room_id=ticket.room_id,
        room_number=room_number,
        department=TicketDepartment(ticket.department),
        priority=TicketPriority(ticket.priority),
        summary=ticket.summary,
        status=TicketStatus(ticket.status),
        created_by=ticket.created_by,
        created_at=ticket.created_at,
    )


class MiniPMSAdapter(GuestRegistryMixin):
    """Built-in PostgreSQL Mini-PMS implementing the PMSAdapter protocol."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    def _is_postgres(self) -> bool:
        bind = self._db.get_bind()
        return bind is not None and bind.dialect.name == "postgresql"

    def _maybe_for_update[T](self, stmt: Select[T]) -> Select[T]:
        return stmt.with_for_update() if self._is_postgres() else stmt

    async def _folio_totals_by_reservation(
        self,
        property_id: UUID,
        reservation_ids: list[UUID],
    ) -> dict[UUID, tuple[Decimal, Decimal]]:
        if not reservation_ids:
            return {}
        charge_sum = _net_charges_expr()
        paid_sum = _net_paid_expr()
        stmt = (
            select(FolioTransaction.reservation_id, charge_sum, paid_sum)
            .where(
                FolioTransaction.property_id == property_id,
                FolioTransaction.reservation_id.in_(reservation_ids),
            )
            .group_by(FolioTransaction.reservation_id)
        )
        rows = (await self._db.execute(stmt)).all()
        return {rid: (_q2(Decimal(str(chg))), _q2(Decimal(str(pd)))) for rid, chg, pd in rows}

    async def _open_ticket_counts(self, property_id: UUID) -> dict[UUID, int]:
        stmt = (
            select(ServiceTicket.room_id, func.count(ServiceTicket.id))
            .where(
                ServiceTicket.property_id == property_id,
                ServiceTicket.status != TicketStatus.DONE.value,
            )
            .group_by(ServiceTicket.room_id)
        )
        rows = (await self._db.execute(stmt)).all()
        return {room_id: int(cnt) for room_id, cnt in rows}

    async def _active_reservations_by_room(
        self,
        property_id: UUID,
        *,
        as_of: date,
    ) -> dict[UUID, Reservation]:
        stmt = select(Reservation).where(
            Reservation.property_id == property_id,
            Reservation.room_id.is_not(None),
            Reservation.status.in_(ACTIVE_RESERVATION_STATUSES),
            Reservation.check_in <= as_of,
            Reservation.check_out > as_of,
        )
        rows = (await self._db.execute(stmt)).scalars().all()
        by_room: dict[UUID, Reservation] = {}
        for res in rows:
            if res.room_id is None:
                continue
            existing = by_room.get(res.room_id)
            if existing is None or res.status == ReservationStatus.CHECKED_IN.value:
                by_room[res.room_id] = res
        return by_room

    async def _assert_room_available(
        self,
        property_id: UUID,
        *,
        room_id: UUID,
        room_number: str,
        check_in: date,
        check_out: date,
        exclude_reservation_id: UUID | None = None,
    ) -> None:
        stmt = select(Reservation.id).where(
            Reservation.property_id == property_id,
            Reservation.room_id == room_id,
            Reservation.status.in_(ACTIVE_RESERVATION_STATUSES),
            Reservation.check_in < check_out,
            Reservation.check_out > check_in,
        )
        if exclude_reservation_id is not None:
            stmt = stmt.where(Reservation.id != exclude_reservation_id)
        # .first(): several bookings may overlap; any one of them is a conflict.
        if (await self._db.execute(stmt)).scalars().first() is not None:
            raise PMSConflictError(
                f"Room {room_number} is already occupied or reserved for those dates"
            )

    async def _assert_room_not_physically_occupied(
        self,
        property_id: UUID,
        *,
        room_id: UUID,
        room_number: str,
        exclude_reservation_id: UUID,
    ) -> None:
        """Block putting a guest into a room another guest has not checked out of yet.

        Date overlap alone is not enough: a departure and an arrival on the same day do not
        overlap, but the arriving guest cannot enter until the departing one has checked out.
        """
        stmt = select(Reservation.guest_name).where(
            Reservation.property_id == property_id,
            Reservation.room_id == room_id,
            Reservation.status == ReservationStatus.CHECKED_IN.value,
            Reservation.id != exclude_reservation_id,
        )
        occupant = (await self._db.execute(stmt)).scalars().first()
        if occupant is not None:
            raise PMSConflictError(
                f"Room {room_number} is still occupied by {occupant} (not checked out yet)"
            )

    async def list_rooms(self, property_id: UUID, *, as_of: date | None = None) -> list[RoomDTO]:
        today = as_of or date.today()
        rooms = (
            (
                await self._db.execute(
                    select(Room)
                    .where(Room.property_id == property_id)
                    .order_by(Room.floor.asc(), Room.number.asc())
                )
            )
            .scalars()
            .all()
        )
        active_by_room = await self._active_reservations_by_room(property_id, as_of=today)
        ticket_counts = await self._open_ticket_counts(property_id)
        res_ids = [r.id for r in active_by_room.values()]
        totals = await self._folio_totals_by_reservation(property_id, res_ids)

        result: list[RoomDTO] = []
        for room in rooms:
            active_res = active_by_room.get(room.id)
            res_dto = (
                _to_reservation_dto(active_res, room.number, totals.get(active_res.id))
                if active_res
                else None
            )
            result.append(
                RoomDTO(
                    id=room.id,
                    property_id=room.property_id,
                    number=room.number,
                    floor=room.floor,
                    category=RoomCategory(room.category),
                    housekeeping_status=HousekeepingStatus(room.housekeeping_status),
                    base_rate=room.base_rate,
                    is_occupied=active_res is not None,
                    active_reservation=res_dto,
                    open_ticket_count=ticket_counts.get(room.id, 0),
                )
            )
        return result

    async def get_room_and_reservation(
        self,
        property_id: UUID,
        room_number: str,
    ) -> RoomDTO:
        normalized = room_number.strip()
        room = (
            await self._db.execute(
                select(Room).where(
                    Room.property_id == property_id,
                    Room.number == normalized,
                )
            )
        ).scalar_one_or_none()
        if room is None:
            raise PMSNotFoundError(f"Room {normalized} not found")

        # Same "who is in this room today" semantics as `list_rooms` (Room Board):
        # a checked-in guest always wins, otherwise the stay covering today.
        # Stale past or future-only reservations must not shadow the current guest.
        today = date.today()
        res_stmt = (
            select(Reservation)
            .where(
                Reservation.property_id == property_id,
                Reservation.room_id == room.id,
                Reservation.status.in_(ACTIVE_RESERVATION_STATUSES),
            )
            .order_by(Reservation.check_in.asc())
        )
        candidates = (await self._db.execute(res_stmt)).scalars().all()
        active_res: Reservation | None = next(
            (c for c in candidates if c.status == ReservationStatus.CHECKED_IN.value), None
        )
        if active_res is None:
            active_res = next((c for c in candidates if c.check_in <= today < c.check_out), None)

        ticket_counts = await self._open_ticket_counts(property_id)
        totals = (
            await self._folio_totals_by_reservation(property_id, [active_res.id])
            if active_res
            else {}
        )
        return RoomDTO(
            id=room.id,
            property_id=room.property_id,
            number=room.number,
            floor=room.floor,
            category=RoomCategory(room.category),
            housekeeping_status=HousekeepingStatus(room.housekeeping_status),
            base_rate=room.base_rate,
            is_occupied=active_res is not None,
            active_reservation=(
                _to_reservation_dto(active_res, room.number, totals.get(active_res.id))
                if active_res
                else None
            ),
            open_ticket_count=ticket_counts.get(room.id, 0),
        )

    async def find_available_rooms(
        self,
        property_id: UUID,
        *,
        check_in: date,
        check_out: date,
        category: RoomCategory | None = None,
        only_clean: bool = True,
        exclude_reservation_id: UUID | None = None,
    ) -> list[RoomDTO]:
        if check_out <= check_in:
            raise PMSConflictError("check_out must be after check_in")

        busy_stmt = select(Reservation.room_id).where(
            Reservation.property_id == property_id,
            Reservation.room_id.is_not(None),
            Reservation.status.in_(ACTIVE_RESERVATION_STATUSES),
            Reservation.check_in < check_out,
            Reservation.check_out > check_in,
        )
        if exclude_reservation_id is not None:
            busy_stmt = busy_stmt.where(Reservation.id != exclude_reservation_id)

        busy_room_ids = {rid for rid in (await self._db.execute(busy_stmt)).scalars().all() if rid}
        if only_clean:
            # "Clean" rooms are offered for immediate use: a guest still in house (departing
            # today, not yet checked out) makes the room unusable right now.
            in_house_stmt = select(Reservation.room_id).where(
                Reservation.property_id == property_id,
                Reservation.room_id.is_not(None),
                Reservation.status == ReservationStatus.CHECKED_IN.value,
            )
            if exclude_reservation_id is not None:
                in_house_stmt = in_house_stmt.where(Reservation.id != exclude_reservation_id)
            busy_room_ids |= {
                rid for rid in (await self._db.execute(in_house_stmt)).scalars().all() if rid
            }

        room_stmt = select(Room).where(
            Room.property_id == property_id,
            Room.housekeeping_status != HousekeepingStatus.OUT_OF_ORDER.value,
        )
        if category is not None:
            room_stmt = room_stmt.where(Room.category == category.value)
        if only_clean:
            room_stmt = room_stmt.where(Room.housekeeping_status == HousekeepingStatus.CLEAN.value)
        room_stmt = room_stmt.order_by(Room.floor.asc(), Room.number.asc())

        rooms = (await self._db.execute(room_stmt)).scalars().all()
        ticket_counts = await self._open_ticket_counts(property_id)

        return [
            RoomDTO(
                id=room.id,
                property_id=room.property_id,
                number=room.number,
                floor=room.floor,
                category=RoomCategory(room.category),
                housekeeping_status=HousekeepingStatus(room.housekeeping_status),
                base_rate=room.base_rate,
                is_occupied=False,
                active_reservation=None,
                open_ticket_count=ticket_counts.get(room.id, 0),
            )
            for room in rooms
            if room.id not in busy_room_ids
        ]

    async def list_reservations(
        self,
        property_id: UUID,
        *,
        status: ReservationStatus | None = None,
        room_number: str | None = None,
    ) -> list[ReservationDTO]:
        stmt = (
            select(Reservation)
            .options(selectinload(Reservation.room))
            .where(Reservation.property_id == property_id)
        )
        if status is not None:
            stmt = stmt.where(Reservation.status == status.value)
        if room_number is not None and room_number.strip():
            stmt = stmt.join(Room, Room.id == Reservation.room_id).where(
                Room.number == room_number.strip()
            )
        stmt = stmt.order_by(Reservation.check_in.asc(), Reservation.guest_name.asc())
        rows = (await self._db.execute(stmt)).scalars().all()
        totals = await self._folio_totals_by_reservation(property_id, [r.id for r in rows])
        return [
            _to_reservation_dto(r, r.room.number if r.room else None, totals.get(r.id))
            for r in rows
        ]

    async def get_front_desk_today(
        self,
        property_id: UUID,
        *,
        target_date: date | None = None,
    ) -> FrontDeskTodayDTO:
        biz_date = target_date or date.today()
        rooms = (
            (await self._db.execute(select(Room).where(Room.property_id == property_id)))
            .scalars()
            .all()
        )
        reservations = (
            (
                await self._db.execute(
                    select(Reservation)
                    .options(selectinload(Reservation.room))
                    .where(
                        Reservation.property_id == property_id,
                        Reservation.status.in_(NON_CANCELLED_STATUSES),
                    )
                    .order_by(Reservation.guest_name.asc())
                )
            )
            .scalars()
            .all()
        )
        totals = await self._folio_totals_by_reservation(property_id, [r.id for r in reservations])

        arrivals: list[ReservationDTO] = []
        in_house: list[ReservationDTO] = []
        departures: list[ReservationDTO] = []
        occupied_room_ids: set[UUID] = set()
        expected_revenue = Decimal("0.00")
        staying_count = 0

        for res in reservations:
            dto = _to_reservation_dto(
                res, res.room.number if res.room else None, totals.get(res.id)
            )
            if res.check_in == biz_date and res.status in ACTIVE_RESERVATION_STATUSES:
                arrivals.append(dto)
            if res.status == ReservationStatus.CHECKED_IN.value:
                in_house.append(dto)
            if res.check_out == biz_date and res.status in (
                ReservationStatus.CHECKED_IN.value,
                ReservationStatus.CHECKED_OUT.value,
            ):
                departures.append(dto)

            if (
                res.status in ACTIVE_RESERVATION_STATUSES
                and res.check_in <= biz_date < res.check_out
            ):
                staying_count += 1
                expected_revenue += res.nightly_rate
                if res.room_id is not None:
                    occupied_room_ids.add(res.room_id)

        total_rooms = len(rooms)
        occupied_rooms = len(occupied_room_ids) if occupied_room_ids else staying_count
        available_clean_rooms = sum(
            1
            for room in rooms
            if room.id not in occupied_room_ids
            and room.housekeeping_status == HousekeepingStatus.CLEAN.value
        )
        occupancy_pct = round((occupied_rooms / total_rooms) * 100.0, 1) if total_rooms > 0 else 0.0
        adr_today = _q2(expected_revenue / staying_count) if staying_count > 0 else Decimal("0.00")
        revpar_today = _q2(expected_revenue / total_rooms) if total_rooms > 0 else Decimal("0.00")

        return FrontDeskTodayDTO(
            business_date=biz_date,
            total_rooms=total_rooms,
            occupied_rooms=occupied_rooms,
            available_clean_rooms=available_clean_rooms,
            occupancy_pct=occupancy_pct,
            adr_today=adr_today,
            revpar_today=revpar_today,
            expected_room_revenue_today=_q2(expected_revenue),
            arrivals=arrivals,
            in_house=in_house,
            departures=departures,
        )

    async def get_occupancy_calendar(
        self,
        property_id: UUID,
        *,
        start_date: date | None = None,
        days: int = 14,
    ) -> OccupancyCalendarDTO:
        start = start_date or date.today()
        end = start + timedelta(days=days)
        rooms = await self.list_rooms(property_id, as_of=start)

        rows = (
            (
                await self._db.execute(
                    select(Reservation)
                    .options(selectinload(Reservation.room))
                    .where(
                        Reservation.property_id == property_id,
                        Reservation.status.in_(NON_CANCELLED_STATUSES),
                        Reservation.check_in < end,
                        Reservation.check_out > start,
                    )
                    .order_by(Reservation.check_in.asc(), Reservation.guest_name.asc())
                )
            )
            .scalars()
            .all()
        )
        totals = await self._folio_totals_by_reservation(property_id, [r.id for r in rows])
        res_dtos = [
            _to_reservation_dto(r, r.room.number if r.room else None, totals.get(r.id))
            for r in rows
        ]

        total_rooms = len(rooms)
        daily_occupancy: list[DailyOccupancyDTO] = []
        for offset in range(days):
            day = start + timedelta(days=offset)
            occ_count = 0
            day_rev = Decimal("0.00")
            for r in rows:
                if r.check_in <= day < r.check_out:
                    occ_count += 1
                    day_rev += r.nightly_rate
            occ_pct = round((occ_count / total_rooms) * 100.0, 1) if total_rooms > 0 else 0.0
            daily_occupancy.append(
                DailyOccupancyDTO(
                    stay_date=day,
                    occupied_rooms=occ_count,
                    total_rooms=total_rooms,
                    occupancy_pct=occ_pct,
                    room_revenue=_q2(day_rev),
                )
            )

        return OccupancyCalendarDTO(
            start_date=start,
            days=days,
            rooms=rooms,
            reservations=res_dtos,
            daily_occupancy=daily_occupancy,
        )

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
    ) -> ReservationDTO:
        if check_out <= check_in:
            raise PMSConflictError("check_out must be after check_in")
        # The hotel's Comune rules; an explicit rate (e.g. an exempt guest) overrides it.
        tax_policy = CityTaxPolicy.of(
            await self._db.get(Property, property_id), rate=city_tax_per_night
        )

        room: Room | None = None
        if room_id is not None:
            room = (
                await self._db.execute(
                    select(Room).where(Room.id == room_id, Room.property_id == property_id)
                )
            ).scalar_one_or_none()
            if room is None:
                raise PMSNotFoundError("Room not found")
        elif room_number is not None and room_number.strip():
            room = (
                await self._db.execute(
                    select(Room).where(
                        Room.property_id == property_id,
                        Room.number == room_number.strip(),
                    )
                )
            ).scalar_one_or_none()
            if room is None:
                raise PMSNotFoundError(f"Room {room_number.strip()} not found")

        if room is not None:
            if room.housekeeping_status == HousekeepingStatus.OUT_OF_ORDER.value:
                raise PMSConflictError(f"Room {room.number} is out of order")
            await self._assert_room_available(
                property_id,
                room_id=room.id,
                room_number=room.number,
                check_in=check_in,
                check_out=check_out,
            )

        effective_rate = _q2(
            nightly_rate
            if nightly_rate is not None
            else (room.base_rate if room is not None else Decimal("180.00"))
        )
        effective_tax = tax_policy.rate

        res = Reservation(
            property_id=property_id,
            guest_name=guest_name.strip(),
            guest_email=guest_email.strip() if guest_email and guest_email.strip() else None,
            guest_phone=guest_phone.strip() if guest_phone and guest_phone.strip() else None,
            adults=adults,
            children=children,
            room_id=room.id if room is not None else None,
            check_in=check_in,
            check_out=check_out,
            source=source.value,
            partner_name=partner_name.strip() if partner_name and partner_name.strip() else None,
            rate_plan=rate_plan.strip() or "BAR",
            nightly_rate=effective_rate,
            city_tax_per_night=effective_tax,
            notes=notes.strip() if notes and notes.strip() else None,
            status=ReservationStatus.CONFIRMED.value,
        )
        self._db.add(res)
        await self._db.flush()

        nights = max(1, (check_out - check_in).days)
        room_total = _q2(effective_rate * nights)
        total_charges = Decimal("0.00")

        if room_total > 0:
            self._db.add(
                FolioTransaction(
                    property_id=property_id,
                    reservation_id=res.id,
                    entry_type=FolioEntryType.CHARGE.value,
                    charge_category=ChargeCategory.ROOM.value,
                    description=(
                        f"Soggiorno {nights} {'notte' if nights == 1 else 'notti'} "
                        f"({res.rate_plan} · €{effective_rate}/n)"
                    ),
                    amount=room_total,
                    posted_by=actor_user_id,
                )
            )
            total_charges += room_total

        city_tax_total = tax_policy.amount(adults, children, nights)
        if city_tax_total > 0:
            self._db.add(
                FolioTransaction(
                    property_id=property_id,
                    reservation_id=res.id,
                    entry_type=FolioEntryType.CHARGE.value,
                    charge_category=ChargeCategory.CITY_TAX.value,
                    description=tax_policy.describe(adults, children, nights),
                    amount=city_tax_total,
                    posted_by=actor_user_id,
                )
            )
            total_charges += city_tax_total

        if actor_user_id is not None:
            self._db.add(
                AuditEvent(
                    property_id=property_id,
                    actor_id=actor_user_id,
                    event_type="pms.reservation.created",
                    target_type="reservation",
                    target_id=str(res.id),
                    event_metadata={
                        "guest_name": res.guest_name,
                        "room_number": room.number if room else None,
                        "check_in": check_in.isoformat(),
                        "check_out": check_out.isoformat(),
                        "nightly_rate": str(effective_rate),
                    },
                )
            )

        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        await self._db.refresh(res)
        return _to_reservation_dto(
            res,
            room.number if room else None,
            (_q2(total_charges), Decimal("0.00")),
        )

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
    ) -> ReservationDTO:
        res = (
            await self._db.execute(
                select(Reservation)
                .options(selectinload(Reservation.room))
                .where(Reservation.id == reservation_id, Reservation.property_id == property_id)
            )
        ).scalar_one_or_none()
        if res is None:
            raise PMSNotFoundError("Reservation not found")

        new_check_in = check_in if check_in is not None else res.check_in
        new_check_out = check_out if check_out is not None else res.check_out
        if new_check_out <= new_check_in:
            raise PMSConflictError("check_out must be after check_in")

        target_room = res.room
        if room_number is not None:
            cleaned_num = room_number.strip()
            if cleaned_num:
                target_room = (
                    await self._db.execute(
                        select(Room).where(
                            Room.property_id == property_id,
                            Room.number == cleaned_num,
                        )
                    )
                ).scalar_one_or_none()
                if target_room is None:
                    raise PMSNotFoundError(f"Room {cleaned_num} not found")
                if target_room.housekeeping_status == HousekeepingStatus.OUT_OF_ORDER.value:
                    raise PMSConflictError(f"Room {target_room.number} is out of order")
            else:
                target_room = None

        next_status = status.value if status is not None else res.status
        if target_room is not None and next_status in ACTIVE_RESERVATION_STATUSES:
            await self._assert_room_available(
                property_id,
                room_id=target_room.id,
                room_number=target_room.number,
                check_in=new_check_in,
                check_out=new_check_out,
                exclude_reservation_id=res.id,
            )

        if guest_name is not None:
            res.guest_name = guest_name.strip()
        if guest_email is not None:
            res.guest_email = guest_email.strip() or None
        if guest_phone is not None:
            res.guest_phone = guest_phone.strip() or None
        if adults is not None:
            res.adults = adults
        if children is not None:
            res.children = children
        res.room_id = target_room.id if target_room is not None else None
        res.check_in = new_check_in
        res.check_out = new_check_out
        if source is not None:
            res.source = source.value
        if partner_name is not None:
            res.partner_name = partner_name.strip() or None
        if rate_plan is not None:
            res.rate_plan = rate_plan.strip() or "BAR"
        if nightly_rate is not None:
            res.nightly_rate = _q2(nightly_rate)
        if notes is not None:
            res.notes = notes.strip() or None
        if status is not None:
            res.status = status.value

        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        await self._db.refresh(res)
        totals = await self._folio_totals_by_reservation(property_id, [res.id])
        return _to_reservation_dto(
            res,
            target_room.number if target_room else None,
            totals.get(res.id),
        )

    async def check_in_reservation(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        actor_user_id: UUID,
        room_number: str | None = None,
        auto_commit: bool = True,
    ) -> ReservationDTO:
        res = (
            await self._db.execute(
                self._maybe_for_update(
                    select(Reservation).where(
                        Reservation.id == reservation_id,
                        Reservation.property_id == property_id,
                    )
                )
            )
        ).scalar_one_or_none()
        if res is None:
            raise PMSNotFoundError("Reservation not found")

        if res.status != ReservationStatus.CONFIRMED.value:
            raise PMSConflictError(f"Cannot check in reservation in status '{res.status}'")

        room: Room | None = None
        if room_number is not None and room_number.strip():
            room = (
                await self._db.execute(
                    self._maybe_for_update(
                        select(Room).where(
                            Room.property_id == property_id,
                            Room.number == room_number.strip(),
                        )
                    )
                )
            ).scalar_one_or_none()
            if room is None:
                raise PMSNotFoundError(f"Room {room_number.strip()} not found")
        elif res.room_id is not None:
            room = (
                await self._db.execute(
                    self._maybe_for_update(
                        select(Room).where(Room.id == res.room_id, Room.property_id == property_id)
                    )
                )
            ).scalar_one_or_none()

        if room is None:
            raise PMSConflictError("Assign a room before checking in")

        if room.housekeeping_status != HousekeepingStatus.CLEAN.value:
            raise PMSConflictError(
                f"Room {room.number} is not ready for check-in (status: {room.housekeeping_status})"
            )

        await self._assert_room_not_physically_occupied(
            property_id,
            room_id=room.id,
            room_number=room.number,
            exclude_reservation_id=res.id,
        )

        await self._assert_room_available(
            property_id,
            room_id=room.id,
            room_number=room.number,
            check_in=res.check_in,
            check_out=res.check_out,
            exclude_reservation_id=res.id,
        )

        res.room_id = room.id
        res.status = ReservationStatus.CHECKED_IN.value

        self._db.add(
            AuditEvent(
                property_id=property_id,
                actor_id=actor_user_id,
                event_type="pms.reservation.checked_in",
                target_type="reservation",
                target_id=str(res.id),
                event_metadata={"guest_name": res.guest_name, "room_number": room.number},
            )
        )

        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        await self._db.refresh(res)
        totals = await self._folio_totals_by_reservation(property_id, [res.id])
        return _to_reservation_dto(res, room.number, totals.get(res.id))

    async def check_out_reservation(
        self,
        property_id: UUID,
        reservation_id: UUID,
        *,
        actor_user_id: UUID,
        auto_commit: bool = True,
    ) -> ReservationDTO:
        res = (
            await self._db.execute(
                self._maybe_for_update(
                    select(Reservation).where(
                        Reservation.id == reservation_id,
                        Reservation.property_id == property_id,
                    )
                )
            )
        ).scalar_one_or_none()
        if res is None:
            raise PMSNotFoundError("Reservation not found")

        if res.status != ReservationStatus.CHECKED_IN.value:
            raise PMSConflictError(f"Cannot check out reservation in status '{res.status}'")

        room: Room | None = None
        if res.room_id is not None:
            room = (
                await self._db.execute(
                    self._maybe_for_update(
                        select(Room).where(Room.id == res.room_id, Room.property_id == property_id)
                    )
                )
            ).scalar_one_or_none()
            if room is not None:
                room.housekeeping_status = HousekeepingStatus.DIRTY.value
                self._db.add(
                    ServiceTicket(
                        property_id=property_id,
                        room_id=room.id,
                        department=TicketDepartment.HOUSEKEEPING.value,
                        priority=TicketPriority.NORMAL.value,
                        summary=(
                            f"Riassetto partenza camera {room.number} (ospite {res.guest_name})"
                        )[:500],
                        status=TicketStatus.OPEN.value,
                        created_by=actor_user_id,
                    )
                )

        res.status = ReservationStatus.CHECKED_OUT.value
        self._db.add(
            AuditEvent(
                property_id=property_id,
                actor_id=actor_user_id,
                event_type="pms.reservation.checked_out",
                target_type="reservation",
                target_id=str(res.id),
                event_metadata={
                    "guest_name": res.guest_name,
                    "room_number": room.number if room else None,
                },
            )
        )

        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        await self._db.refresh(res)
        totals = await self._folio_totals_by_reservation(property_id, [res.id])
        return _to_reservation_dto(res, room.number if room else None, totals.get(res.id))

    async def suggest_city_tax(
        self, property_id: UUID, reservation_id: UUID
    ) -> CityTaxSuggestionDTO:
        res = (
            await self._db.execute(
                select(Reservation).where(
                    Reservation.id == reservation_id, Reservation.property_id == property_id
                )
            )
        ).scalar_one_or_none()
        if res is None:
            raise PMSNotFoundError("Reservation not found")
        prop = await self._db.get(Property, property_id)
        policy = CityTaxPolicy.of(prop, rate=res.city_tax_per_night)
        nights = (res.check_out - res.check_in).days
        expected = policy.amount(res.adults, res.children, nights)

        net = case(
            (FolioTransaction.entry_type == FolioEntryType.CHARGE.value, FolioTransaction.amount),
            (
                FolioTransaction.entry_type == FolioEntryType.ADJUSTMENT.value,
                -FolioTransaction.amount,
            ),
            else_=0,
        )
        charged = (
            await self._db.execute(
                select(func.coalesce(func.sum(net), 0)).where(
                    FolioTransaction.reservation_id == res.id,
                    FolioTransaction.charge_category == ChargeCategory.CITY_TAX.value,
                )
            )
        ).scalar_one()
        already = _q2(Decimal(str(charged)))
        return CityTaxSuggestionDTO(
            city=prop.city if prop else None,
            rate=policy.rate,
            taxable_guests=policy.taxable_guests(res.adults, res.children),
            taxable_nights=policy.taxable_nights(nights),
            expected_total=expected,
            already_charged=already,
            amount=max(Decimal("0.00"), _q2(expected - already)),
            description=policy.describe(res.adults, res.children, nights),
        )

    async def get_reservation_folio(
        self,
        property_id: UUID,
        reservation_id: UUID,
    ) -> ReservationFolioDTO:
        res = (
            await self._db.execute(
                select(Reservation)
                .options(selectinload(Reservation.room), selectinload(Reservation.folio_entries))
                .where(Reservation.id == reservation_id, Reservation.property_id == property_id)
            )
        ).scalar_one_or_none()
        if res is None:
            raise PMSNotFoundError("Reservation not found")

        reversed_by_line: dict[UUID, Decimal] = {}
        for e in res.folio_entries:
            if e.reverses_id is not None:
                reversed_by_line[e.reverses_id] = (
                    reversed_by_line.get(e.reverses_id, Decimal("0.00")) + e.amount
                )
        return ReservationFolioDTO(
            reservation=_to_reservation_dto(
                res,
                res.room.number if res.room else None,
                _net_folio_totals(res.folio_entries),
            ),
            entries=[
                _to_folio_dto(e, reversed_by_line.get(e.id, Decimal("0.00")))
                for e in sorted(res.folio_entries, key=lambda x: x.posted_at)
            ],
        )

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
    ) -> FolioTransactionDTO:
        if amount <= 0:
            raise PMSConflictError("Transaction amount must be positive")

        if entry_type in (FolioEntryType.ADJUSTMENT, FolioEntryType.REFUND):
            raise PMSConflictError("Storni e sconti si registrano con la funzione Storna / Sconto.")

        if entry_type == FolioEntryType.CHARGE and charge_category is None:
            raise PMSConflictError("charge_category is required for folio charges")

        if entry_type == FolioEntryType.PAYMENT and payment_method is None:
            raise PMSConflictError("payment_method is required for folio payments")

        effective_brand = card_brand
        if entry_type == FolioEntryType.PAYMENT and payment_method == PaymentMethod.CARD:
            if effective_brand is None:
                effective_brand = CardBrand.VISA
        else:
            effective_brand = None

        res = (
            await self._db.execute(
                select(Reservation).where(
                    Reservation.id == reservation_id,
                    Reservation.property_id == property_id,
                )
            )
        ).scalar_one_or_none()
        if res is None:
            raise PMSNotFoundError("Reservation not found")

        entry = FolioTransaction(
            property_id=property_id,
            reservation_id=res.id,
            entry_type=entry_type.value,
            charge_category=charge_category.value
            if entry_type == FolioEntryType.CHARGE and charge_category
            else None,
            payment_method=payment_method.value
            if entry_type == FolioEntryType.PAYMENT and payment_method
            else None,
            card_brand=effective_brand.value if effective_brand else None,
            description=description.strip()[:300],
            amount=_q2(amount),
            posted_by=actor_user_id,
        )
        self._db.add(entry)
        await self._db.flush()

        if actor_user_id is not None:
            self._db.add(
                AuditEvent(
                    property_id=property_id,
                    actor_id=actor_user_id,
                    event_type="pms.folio.posted",
                    target_type="reservation",
                    target_id=str(res.id),
                    event_metadata={
                        "entry_type": entry.entry_type,
                        "amount": str(entry.amount),
                        "payment_method": entry.payment_method,
                        "card_brand": entry.card_brand,
                        "charge_category": entry.charge_category,
                    },
                )
            )

        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        await self._db.refresh(entry)
        return _to_folio_dto(entry)

    # ------------------------------------------------------------------ storni / sconti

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
        clean_reason = reason.strip()
        if len(clean_reason) < 3:
            raise PMSConflictError("Scrivi il motivo dello storno o dello sconto.")
        if amount is not None and amount <= 0:
            raise PMSConflictError("L'importo deve essere maggiore di zero.")

        res = (
            await self._db.execute(
                self._maybe_for_update(
                    select(Reservation).where(
                        Reservation.id == reservation_id,
                        Reservation.property_id == property_id,
                    )
                )
            )
        ).scalar_one_or_none()
        if res is None:
            raise PMSNotFoundError("Reservation not found")

        entries = (
            (
                await self._db.execute(
                    select(FolioTransaction).where(
                        FolioTransaction.reservation_id == res.id,
                        FolioTransaction.property_id == property_id,
                    )
                )
            )
            .scalars()
            .all()
        )

        if reverses_transaction_id is not None:
            original = next((e for e in entries if e.id == reverses_transaction_id), None)
            if original is None:
                raise PMSNotFoundError("Riga non trovata sul conto di questa prenotazione.")
            if original.entry_type not in (
                FolioEntryType.CHARGE.value,
                FolioEntryType.PAYMENT.value,
            ):
                raise PMSConflictError("Si possono stornare solo addebiti e incassi.")
            already = sum(
                (e.amount for e in entries if e.reverses_id == original.id), Decimal("0.00")
            )
            remaining = _q2(original.amount - already)
            if remaining <= 0:
                raise PMSConflictError("Questa riga è già stata stornata per intero.")
            value = _q2(amount) if amount is not None else remaining
            if value > remaining:
                raise PMSConflictError(
                    f"Lo storno supera quanto resta sulla riga (massimo € {remaining})."
                )
            is_payment = original.entry_type == FolioEntryType.PAYMENT.value
            entry = FolioTransaction(
                property_id=property_id,
                reservation_id=res.id,
                entry_type=(
                    FolioEntryType.REFUND.value if is_payment else FolioEntryType.ADJUSTMENT.value
                ),
                charge_category=None if is_payment else original.charge_category,
                payment_method=original.payment_method if is_payment else None,
                card_brand=original.card_brand if is_payment else None,
                description=f"Storno: {original.description}"[:300],
                amount=value,
                reverses_id=original.id,
                reason=clean_reason[:300],
                posted_by=actor_user_id,
            )
        else:
            if charge_category is None:
                raise PMSConflictError("Indica su quale voce fare lo sconto.")
            if amount is None:
                raise PMSConflictError("Indica l'importo dello sconto.")
            net_in_category = Decimal("0.00")
            for e in entries:
                if e.charge_category != charge_category.value:
                    continue
                if e.entry_type == FolioEntryType.CHARGE.value:
                    net_in_category += e.amount
                elif e.entry_type == FolioEntryType.ADJUSTMENT.value:
                    net_in_category -= e.amount
            net_in_category = _q2(net_in_category)
            value = _q2(amount)
            if value > net_in_category:
                raise PMSConflictError(
                    f"Lo sconto supera gli addebiti «{CHARGE_CATEGORY_LABELS[charge_category]}» "
                    f"del conto (massimo € {max(net_in_category, Decimal('0.00'))})."
                )
            entry = FolioTransaction(
                property_id=property_id,
                reservation_id=res.id,
                entry_type=FolioEntryType.ADJUSTMENT.value,
                charge_category=charge_category.value,
                description=f"Sconto {CHARGE_CATEGORY_LABELS[charge_category]}"[:300],
                amount=value,
                reason=clean_reason[:300],
                posted_by=actor_user_id,
            )

        self._db.add(entry)
        await self._db.flush()
        if actor_user_id is not None:
            self._db.add(
                AuditEvent(
                    property_id=property_id,
                    actor_id=actor_user_id,
                    event_type="pms.folio.adjusted",
                    target_type="reservation",
                    target_id=str(res.id),
                    event_metadata={
                        "entry_type": entry.entry_type,
                        "amount": str(entry.amount),
                        "charge_category": entry.charge_category,
                        "reverses_id": str(entry.reverses_id) if entry.reverses_id else None,
                        "reason": entry.reason,
                    },
                )
            )
        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        await self._db.refresh(entry)
        return _to_folio_dto(entry)

    # ------------------------------------------------------------------ night audit

    async def get_night_audit(self, property_id: UUID, business_date: date) -> NightAuditDTO:
        closed = (
            await self._db.execute(
                select(NightAudit)
                .options(selectinload(NightAudit.closer))
                .where(
                    NightAudit.property_id == property_id,
                    NightAudit.business_date == business_date,
                )
            )
        ).scalar_one_or_none()

        rooms = (
            (await self._db.execute(select(Room).where(Room.property_id == property_id)))
            .scalars()
            .all()
        )
        reservations = (
            (
                await self._db.execute(
                    select(Reservation)
                    .options(selectinload(Reservation.room))
                    .where(
                        Reservation.property_id == property_id,
                        Reservation.status.in_(NON_CANCELLED_STATUSES),
                        Reservation.check_in <= business_date,
                        Reservation.check_out >= business_date,
                    )
                    .order_by(Reservation.check_in.asc(), Reservation.guest_name.asc())
                )
            )
            .scalars()
            .all()
        )
        # Departed guests who still owe money (any date up to the business day).
        departed = (
            (
                await self._db.execute(
                    select(Reservation)
                    .options(selectinload(Reservation.room))
                    .where(
                        Reservation.property_id == property_id,
                        Reservation.status == ReservationStatus.CHECKED_OUT.value,
                        Reservation.check_out <= business_date,
                    )
                )
            )
            .scalars()
            .all()
        )
        # Bookings that should have arrived on/before the business day but never did.
        overdue = (
            (
                await self._db.execute(
                    select(Reservation)
                    .options(selectinload(Reservation.room))
                    .where(
                        Reservation.property_id == property_id,
                        Reservation.status == ReservationStatus.CONFIRMED.value,
                        Reservation.check_in <= business_date,
                    )
                    .order_by(Reservation.check_in.asc(), Reservation.guest_name.asc())
                )
            )
            .scalars()
            .all()
        )
        # Guests who should have left by the business day but are still checked in.
        overdue_departures = (
            (
                await self._db.execute(
                    select(Reservation)
                    .options(selectinload(Reservation.room))
                    .where(
                        Reservation.property_id == property_id,
                        Reservation.status == ReservationStatus.CHECKED_IN.value,
                        Reservation.check_out <= business_date,
                    )
                    .order_by(Reservation.check_out.asc())
                )
            )
            .scalars()
            .all()
        )
        all_ids = list({r.id for r in (*reservations, *departed, *overdue, *overdue_departures)})
        totals = await self._folio_totals_by_reservation(property_id, all_ids)

        def dto(r: Reservation) -> ReservationDTO:
            return _to_reservation_dto(r, r.room.number if r.room else None, totals.get(r.id))

        arrivals_expected = sum(1 for r in reservations if r.check_in == business_date)
        arrivals_checked_in = sum(
            1
            for r in reservations
            if r.check_in == business_date and r.status != ReservationStatus.CONFIRMED.value
        )
        departures_expected = sum(
            1
            for r in reservations
            if r.check_out == business_date and r.status != ReservationStatus.CONFIRMED.value
        )
        departures_checked_out = sum(
            1
            for r in reservations
            if r.check_out == business_date and r.status == ReservationStatus.CHECKED_OUT.value
        )
        pending_arrivals = [dto(r) for r in overdue]
        pending_departures = [dto(r) for r in overdue_departures]
        unpaid_departures = [
            d for d in (dto(r) for r in departed) if d.balance_due > Decimal("0.00")
        ]
        unpaid_departures.sort(key=lambda d: d.check_out, reverse=True)

        # The night of `business_date` is sold if a stay covers it.
        night_room_ids = {
            r.room_id
            for r in reservations
            if r.room_id is not None
            and r.check_in <= business_date < r.check_out
            and r.status
            in (ReservationStatus.CHECKED_IN.value, ReservationStatus.CHECKED_OUT.value)
        }
        in_house_count = sum(
            1 for r in reservations if r.status == ReservationStatus.CHECKED_IN.value
        )
        total_rooms = len(rooms)
        occupied_rooms = len(night_room_ids)

        start_dt = datetime.combine(business_date, time.min, tzinfo=UTC)
        end_dt = start_dt + timedelta(days=1)
        day_lines = (
            (
                await self._db.execute(
                    select(FolioTransaction)
                    .options(
                        selectinload(FolioTransaction.reservation).selectinload(Reservation.room),
                        selectinload(FolioTransaction.poster),
                    )
                    .where(
                        FolioTransaction.property_id == property_id,
                        FolioTransaction.posted_at >= start_dt,
                        FolioTransaction.posted_at < end_dt,
                    )
                    .order_by(FolioTransaction.posted_at.asc())
                )
            )
            .scalars()
            .all()
        )
        pay: dict[PaymentMethod, list[Decimal | int]] = {
            m: [0, Decimal("0.00")] for m in PaymentMethod
        }
        chg: dict[ChargeCategory, list[Decimal | int]] = {
            c: [0, Decimal("0.00")] for c in ChargeCategory
        }
        total_adjustments = Decimal("0.00")
        adjustment_lines: list[AuditFolioLineDTO] = []
        for tx in day_lines:
            if tx.entry_type == FolioEntryType.PAYMENT.value:
                bucket = pay[PaymentMethod(tx.payment_method or PaymentMethod.CASH.value)]
                bucket[0] = int(bucket[0]) + 1
                bucket[1] = Decimal(bucket[1]) + tx.amount
            elif tx.entry_type == FolioEntryType.REFUND.value:
                bucket = pay[PaymentMethod(tx.payment_method or PaymentMethod.CASH.value)]
                bucket[1] = Decimal(bucket[1]) - tx.amount
            elif tx.entry_type == FolioEntryType.CHARGE.value:
                bucket = chg[ChargeCategory(tx.charge_category or ChargeCategory.OTHER.value)]
                bucket[0] = int(bucket[0]) + 1
                bucket[1] = Decimal(bucket[1]) + tx.amount
            elif tx.entry_type == FolioEntryType.ADJUSTMENT.value:
                bucket = chg[ChargeCategory(tx.charge_category or ChargeCategory.OTHER.value)]
                bucket[1] = Decimal(bucket[1]) - tx.amount
            if tx.entry_type in (FolioEntryType.ADJUSTMENT.value, FolioEntryType.REFUND.value):
                total_adjustments += tx.amount
                res_obj = tx.reservation
                adjustment_lines.append(
                    AuditFolioLineDTO(
                        id=tx.id,
                        reservation_id=tx.reservation_id,
                        guest_name=res_obj.guest_name if res_obj else "Ospite",
                        room_number=res_obj.room.number if res_obj and res_obj.room else None,
                        entry_type=FolioEntryType(tx.entry_type),
                        description=tx.description,
                        reason=tx.reason,
                        amount=_q2(tx.amount),
                        posted_by_name=tx.poster.full_name if tx.poster else None,
                        posted_at=tx.posted_at,
                    )
                )

        payments_by_method = [
            AmountByCategoryDTO(
                key=m.value,
                label=PAYMENT_METHOD_LABELS[m],
                transaction_count=int(v[0]),
                total_amount=_q2(Decimal(v[1])),
            )
            for m, v in pay.items()
            if int(v[0]) > 0 or Decimal(v[1]) != 0
        ]
        charges_by_category = [
            AmountByCategoryDTO(
                key=c.value,
                label=CHARGE_CATEGORY_LABELS[c],
                transaction_count=int(v[0]),
                total_amount=_q2(Decimal(v[1])),
            )
            for c, v in chg.items()
            if int(v[0]) > 0 or Decimal(v[1]) != 0
        ]
        dirty_rooms = sum(
            1 for r in rooms if r.housekeeping_status == HousekeepingStatus.DIRTY.value
        )
        open_tickets = int(
            (
                await self._db.execute(
                    select(func.count(ServiceTicket.id)).where(
                        ServiceTicket.property_id == property_id,
                        ServiceTicket.status != TicketStatus.DONE.value,
                    )
                )
            ).scalar_one()
        )

        warnings: list[str] = []
        if pending_arrivals:
            warnings.append(
                f"{len(pending_arrivals)} arrivi non registrati: verranno segnati no show "
                "alla chiusura (se confermi)."
            )
        if pending_departures:
            warnings.append(
                f"{len(pending_departures)} ospiti dovevano partire ma risultano ancora in casa: "
                "fai il check-out o prolunga il soggiorno."
            )
        if unpaid_departures:
            warnings.append(
                f"{len(unpaid_departures)} ospiti partiti con il conto ancora da saldare."
            )
        unregistered = await self.reservations_missing_registration(
            [r.id for r in reservations if r.status == ReservationStatus.CHECKED_IN.value]
        )
        if unregistered:
            warnings.append(
                f"{len(unregistered)} camere in casa senza scheda ospite: compilala dal "
                "documento prima di inviare le schedine alla Questura."
            )
        if adjustment_lines:
            warnings.append(
                f"{len(adjustment_lines)} storni/sconti registrati oggi "
                f"(€{_q2(total_adjustments)}): controlla i motivi."
            )

        return NightAuditDTO(
            business_date=business_date,
            is_closed=closed is not None,
            closed_at=closed.closed_at if closed else None,
            closed_by_name=closed.closer.full_name if closed and closed.closer else None,
            close_notes=closed.notes if closed else None,
            total_rooms=total_rooms,
            occupied_rooms=occupied_rooms,
            occupancy_pct=(
                round(occupied_rooms / total_rooms * 100.0, 1) if total_rooms > 0 else 0.0
            ),
            in_house_count=in_house_count,
            arrivals_expected=arrivals_expected,
            arrivals_checked_in=arrivals_checked_in,
            departures_expected=departures_expected,
            departures_checked_out=departures_checked_out,
            pending_arrivals=pending_arrivals,
            pending_departures=pending_departures,
            unpaid_departures=unpaid_departures[:30],
            payments_by_method=payments_by_method,
            charges_by_category=charges_by_category,
            total_payments=_q2(sum((p.total_amount for p in payments_by_method), Decimal(0))),
            total_charges=_q2(sum((c.total_amount for c in charges_by_category), Decimal(0))),
            total_adjustments=_q2(total_adjustments),
            adjustments=adjustment_lines,
            dirty_rooms=dirty_rooms,
            open_tickets=open_tickets,
            warnings=warnings,
        )

    async def close_business_day(
        self,
        property_id: UUID,
        business_date: date,
        *,
        actor_user_id: UUID,
        mark_no_shows: bool = True,
        notes: str | None = None,
        auto_commit: bool = True,
    ) -> NightAuditCloseResult:
        if business_date > date.today():
            raise PMSConflictError("Non si può chiudere una giornata futura.")
        existing = (
            await self._db.execute(
                select(NightAudit.id).where(
                    NightAudit.property_id == property_id,
                    NightAudit.business_date == business_date,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise PMSConflictError(
                f"La giornata del {business_date.strftime('%d/%m/%Y')} è già stata chiusa."
            )

        marked: list[ReservationDTO] = []
        if mark_no_shows:
            overdue = (
                (
                    await self._db.execute(
                        self._maybe_for_update(
                            select(Reservation)
                            .options(selectinload(Reservation.room))
                            .where(
                                Reservation.property_id == property_id,
                                Reservation.status == ReservationStatus.CONFIRMED.value,
                                Reservation.check_in <= business_date,
                            )
                        )
                    )
                )
                .scalars()
                .all()
            )
            stamp = business_date.isoformat()
            for res in overdue:
                res.status = ReservationStatus.NO_SHOW.value
                res.notes = (
                    f"{(res.notes or '').strip()}\n[{stamp}] No show (chiusura giornata)".strip()
                )
                marked.append(_to_reservation_dto(res, res.room.number if res.room else None))
            await self._db.flush()

        report = await self.get_night_audit(property_id, business_date)
        audit = NightAudit(
            property_id=property_id,
            business_date=business_date,
            closed_by=actor_user_id,
            notes=notes.strip() if notes and notes.strip() else None,
            summary={
                "occupied_rooms": report.occupied_rooms,
                "total_rooms": report.total_rooms,
                "occupancy_pct": report.occupancy_pct,
                "arrivals_expected": report.arrivals_expected,
                "arrivals_checked_in": report.arrivals_checked_in,
                "departures_expected": report.departures_expected,
                "departures_checked_out": report.departures_checked_out,
                "total_payments": str(report.total_payments),
                "total_charges": str(report.total_charges),
                "total_adjustments": str(report.total_adjustments),
                "payments_by_method": {
                    p.key: str(p.total_amount) for p in report.payments_by_method
                },
                "charges_by_category": {
                    c.key: str(c.total_amount) for c in report.charges_by_category
                },
                "pending_departures": [d.guest_name for d in report.pending_departures],
                "unpaid_departures": len(report.unpaid_departures),
                "marked_no_show": [m.guest_name for m in marked],
                "warnings": report.warnings,
            },
        )
        self._db.add(audit)
        self._db.add(
            AuditEvent(
                property_id=property_id,
                actor_id=actor_user_id,
                event_type="pms.night_audit.closed",
                target_type="business_day",
                target_id=business_date.isoformat(),
                event_metadata={
                    "marked_no_show": [str(m.id) for m in marked],
                    "total_payments": str(report.total_payments),
                },
            )
        )
        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        return NightAuditCloseResult(
            audit=await self.get_night_audit(property_id, business_date),
            marked_no_show=marked,
        )

    async def get_revenue_summary(
        self,
        property_id: UUID,
        *,
        days: int = 30,
        end_date: date | None = None,
    ) -> RevenueSummaryDTO:
        end_d = end_date or date.today()
        start_d = end_d - timedelta(days=days - 1)
        window_end_excl = end_d + timedelta(days=1)

        total_rooms = int(
            (
                await self._db.execute(
                    select(func.count(Room.id)).where(Room.property_id == property_id)
                )
            ).scalar_one()
        )
        available_room_nights = total_rooms * days

        reservations = (
            (
                await self._db.execute(
                    select(Reservation)
                    .options(selectinload(Reservation.room))
                    .where(
                        Reservation.property_id == property_id,
                        Reservation.status.in_(NON_CANCELLED_STATUSES),
                        Reservation.check_in < window_end_excl,
                        Reservation.check_out > start_d,
                    )
                )
            )
            .scalars()
            .all()
        )

        occupied_room_nights = 0
        total_room_revenue = Decimal("0.00")
        channel_stats: dict[ReservationSource, dict[str, Decimal | int]] = {
            src: {"count": 0, "nights": 0, "revenue": Decimal("0.00")} for src in ReservationSource
        }

        for res in reservations:
            overlap_start = max(res.check_in, start_d)
            overlap_end = min(res.check_out, window_end_excl)
            overlap_nights = max(0, (overlap_end - overlap_start).days)
            if overlap_nights == 0:
                continue
            occupied_room_nights += overlap_nights
            rev = _q2(res.nightly_rate * overlap_nights)
            total_room_revenue += rev
            src = ReservationSource(res.source)
            channel_stats[src]["count"] = int(channel_stats[src]["count"]) + 1
            channel_stats[src]["nights"] = int(channel_stats[src]["nights"]) + overlap_nights
            channel_stats[src]["revenue"] = Decimal(channel_stats[src]["revenue"]) + rev

        occupancy_pct = (
            round((occupied_room_nights / available_room_nights) * 100.0, 1)
            if available_room_nights > 0
            else 0.0
        )

        start_dt = datetime.combine(start_d, time.min, tzinfo=UTC)
        end_dt = datetime.combine(window_end_excl, time.min, tzinfo=UTC)
        folio_rows = (
            (
                await self._db.execute(
                    select(FolioTransaction)
                    .options(
                        selectinload(FolioTransaction.reservation).selectinload(Reservation.room)
                    )
                    .where(
                        FolioTransaction.property_id == property_id,
                        FolioTransaction.posted_at >= start_dt,
                        FolioTransaction.posted_at < end_dt,
                    )
                    .order_by(FolioTransaction.posted_at.desc())
                )
            )
            .scalars()
            .all()
        )

        total_extras = Decimal("0.00")
        total_city_tax = Decimal("0.00")
        room_adjustments = Decimal("0.00")
        total_collected = Decimal("0.00")
        method_totals: dict[PaymentMethod, tuple[int, Decimal]] = {
            m: (0, Decimal("0.00")) for m in PaymentMethod
        }
        brand_totals: dict[CardBrand, tuple[int, Decimal]] = {
            b: (0, Decimal("0.00")) for b in CardBrand
        }
        recent_payments: list[RecentPaymentDTO] = []

        for tx in folio_rows:
            if tx.entry_type == FolioEntryType.CHARGE.value:
                if tx.charge_category == ChargeCategory.CITY_TAX.value:
                    total_city_tax += tx.amount
                elif tx.charge_category != ChargeCategory.ROOM.value:
                    total_extras += tx.amount
            elif tx.entry_type == FolioEntryType.ADJUSTMENT.value:
                if tx.charge_category == ChargeCategory.CITY_TAX.value:
                    total_city_tax -= tx.amount
                elif tx.charge_category == ChargeCategory.ROOM.value:
                    room_adjustments += tx.amount
                else:
                    total_extras -= tx.amount
            elif tx.entry_type == FolioEntryType.REFUND.value:
                total_collected -= tx.amount
                pm = PaymentMethod(tx.payment_method or PaymentMethod.CASH.value)
                cnt, amt = method_totals[pm]
                method_totals[pm] = (cnt, _q2(amt - tx.amount))
                refund_brand = CardBrand(tx.card_brand) if tx.card_brand else None
                if pm == PaymentMethod.CARD and refund_brand is not None:
                    b_cnt, b_amt = brand_totals[refund_brand]
                    brand_totals[refund_brand] = (b_cnt, _q2(b_amt - tx.amount))
            elif tx.entry_type == FolioEntryType.PAYMENT.value:
                total_collected += tx.amount
                pm = PaymentMethod(tx.payment_method or PaymentMethod.CASH.value)
                cnt, amt = method_totals[pm]
                method_totals[pm] = (cnt + 1, _q2(amt + tx.amount))

                brand: CardBrand | None = CardBrand(tx.card_brand) if tx.card_brand else None
                if pm == PaymentMethod.CARD and brand is not None:
                    b_cnt, b_amt = brand_totals[brand]
                    brand_totals[brand] = (b_cnt + 1, _q2(b_amt + tx.amount))

                if len(recent_payments) < 15:
                    res_obj = tx.reservation
                    recent_payments.append(
                        RecentPaymentDTO(
                            id=tx.id,
                            reservation_id=tx.reservation_id,
                            guest_name=res_obj.guest_name if res_obj else "Ospite",
                            room_number=res_obj.room.number if res_obj and res_obj.room else None,
                            payment_method=pm,
                            card_brand=brand,
                            description=tx.description,
                            amount=_q2(tx.amount),
                            posted_at=tx.posted_at,
                        )
                    )

        # Room revenue is rate x nights; room discounts/storni posted in the window reduce it.
        total_room_revenue = max(Decimal("0.00"), total_room_revenue - room_adjustments)
        adr = (
            _q2(total_room_revenue / occupied_room_nights)
            if occupied_room_nights > 0
            else Decimal("0.00")
        )
        revpar = (
            _q2(total_room_revenue / available_room_nights)
            if available_room_nights > 0
            else Decimal("0.00")
        )

        # Open balance across all non-cancelled active/departed reservations
        all_folio_sums = (
            await self._db.execute(
                select(_net_charges_expr(), _net_paid_expr())
                .join(Reservation, Reservation.id == FolioTransaction.reservation_id)
                .where(
                    FolioTransaction.property_id == property_id,
                    Reservation.status.in_(NON_CANCELLED_STATUSES),
                )
            )
        ).one()
        open_balance = _q2(
            max(
                Decimal("0.00"),
                Decimal(str(all_folio_sums[0])) - Decimal(str(all_folio_sums[1])),
            )
        )

        payments_by_method = [
            PaymentMethodBreakdownDTO(
                method=m,
                label=PAYMENT_METHOD_LABELS[m],
                transaction_count=method_totals[m][0],
                total_amount=_q2(method_totals[m][1]),
            )
            for m in PaymentMethod
        ]
        card_brand_breakdown = [
            CardBrandBreakdownDTO(
                brand=b,
                label=CARD_BRAND_LABELS[b],
                transaction_count=brand_totals[b][0],
                total_amount=_q2(brand_totals[b][1]),
            )
            for b in CardBrand
        ]
        revenue_by_source = [
            ChannelRevenueDTO(
                source=src,
                label=CHANNEL_LABELS[src],
                reservation_count=int(stats["count"]),
                room_nights=int(stats["nights"]),
                room_revenue=_q2(Decimal(stats["revenue"])),
                adr=(
                    _q2(Decimal(stats["revenue"]) / int(stats["nights"]))
                    if int(stats["nights"]) > 0
                    else Decimal("0.00")
                ),
            )
            for src, stats in channel_stats.items()
        ]

        return RevenueSummaryDTO(
            period_days=days,
            start_date=start_d,
            end_date=end_d,
            total_room_revenue=_q2(total_room_revenue),
            total_extras_revenue=_q2(total_extras),
            total_city_tax=_q2(total_city_tax),
            total_collected=_q2(total_collected),
            open_balance=open_balance,
            occupied_room_nights=occupied_room_nights,
            available_room_nights=available_room_nights,
            occupancy_pct=occupancy_pct,
            adr=adr,
            revpar=revpar,
            payments_by_method=payments_by_method,
            card_brand_breakdown=card_brand_breakdown,
            revenue_by_source=revenue_by_source,
            recent_payments=recent_payments,
        )

    async def list_tickets(
        self,
        property_id: UUID,
        *,
        status: TicketStatus | None = None,
        department: TicketDepartment | None = None,
    ) -> list[TicketDTO]:
        stmt = (
            select(ServiceTicket)
            .options(selectinload(ServiceTicket.room))
            .where(ServiceTicket.property_id == property_id)
        )
        if status is not None:
            stmt = stmt.where(ServiceTicket.status == status.value)
        if department is not None:
            stmt = stmt.where(ServiceTicket.department == department.value)
        stmt = stmt.order_by(ServiceTicket.created_at.desc())
        rows = (await self._db.execute(stmt)).scalars().all()
        return [_to_ticket_dto(t, t.room.number) for t in rows]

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
    ) -> RoomMoveResult:
        """Atomically move a guest reservation to `target_room_number` under row-level locks."""
        normalized_target = target_room_number.strip()

        res_stmt = self._maybe_for_update(
            select(Reservation).where(
                Reservation.id == reservation_id,
                Reservation.property_id == property_id,
            )
        )
        reservation = (await self._db.execute(res_stmt)).scalar_one_or_none()
        if reservation is None:
            raise PMSNotFoundError("Reservation not found")

        if reservation.status not in ACTIVE_RESERVATION_STATUSES:
            raise PMSConflictError(f"Cannot move reservation in status '{reservation.status}'")

        target_lookup = (
            await self._db.execute(
                select(Room.id).where(
                    Room.property_id == property_id,
                    Room.number == normalized_target,
                )
            )
        ).scalar_one_or_none()
        if target_lookup is None:
            raise PMSNotFoundError(f"Target room {normalized_target} not found")

        # Lock involved rooms in deterministic UUID order to prevent deadlocks.
        room_ids_to_lock = sorted(
            {rid for rid in (reservation.room_id, target_lookup) if rid is not None}
        )
        locked_rooms_stmt = self._maybe_for_update(
            select(Room)
            .where(Room.property_id == property_id, Room.id.in_(room_ids_to_lock))
            .order_by(Room.id.asc())
        )
        locked_rooms = {
            r.id: r for r in (await self._db.execute(locked_rooms_stmt)).scalars().all()
        }

        target_room = locked_rooms.get(target_lookup)
        if target_room is None:
            raise PMSNotFoundError(f"Target room {normalized_target} not found")

        source_room = locked_rooms.get(reservation.room_id) if reservation.room_id else None
        if source_room is not None and source_room.id == target_room.id:
            raise PMSConflictError(f"Guest is already assigned to room {target_room.number}")

        if target_room.housekeeping_status == HousekeepingStatus.OUT_OF_ORDER.value:
            raise PMSConflictError(f"Room {target_room.number} is out of order")
        if target_room.housekeeping_status != HousekeepingStatus.CLEAN.value:
            raise PMSConflictError(
                f"Room {target_room.number} is not clean "
                f"(status: {target_room.housekeeping_status})"
            )

        await self._assert_room_available(
            property_id,
            room_id=target_room.id,
            room_number=target_room.number,
            check_in=reservation.check_in,
            check_out=reservation.check_out,
            exclude_reservation_id=reservation.id,
        )
        if reservation.status == ReservationStatus.CHECKED_IN.value:
            await self._assert_room_not_physically_occupied(
                property_id,
                room_id=target_room.id,
                room_number=target_room.number,
                exclude_reservation_id=reservation.id,
            )

        upgrade = (
            is_room_upgrade(RoomCategory(source_room.category), RoomCategory(target_room.category))
            if source_room is not None
            else False
        )
        if upgrade and not allow_upgrade:
            raise PMSUpgradeApprovalRequiredError(
                f"Moving from {source_room.category if source_room else 'unassigned'} "
                f"to {target_room.category} requires manager approval"
            )

        from_number = source_room.number if source_room is not None else None
        reservation.room_id = target_room.id

        hk_ticket: ServiceTicket | None = None
        if source_room is not None and reservation.status == ReservationStatus.CHECKED_IN.value:
            source_room.housekeeping_status = HousekeepingStatus.DIRTY.value
            summary = (
                f"Riassetto camera {source_room.number} dopo spostamento ospite "
                f"{reservation.guest_name} -> {target_room.number}. Motivo: {reason.strip()}"
            )[:500]
            hk_ticket = ServiceTicket(
                property_id=property_id,
                room_id=source_room.id,
                department=TicketDepartment.HOUSEKEEPING.value,
                priority=TicketPriority.NORMAL.value,
                summary=summary,
                status=TicketStatus.OPEN.value,
                created_by=actor_user_id,
            )
            self._db.add(hk_ticket)

        await self._db.flush()
        if auto_commit:
            await self._db.commit()
            await self._db.refresh(reservation)
            if hk_ticket is not None:
                await self._db.refresh(hk_ticket)

        totals = await self._folio_totals_by_reservation(property_id, [reservation.id])
        return RoomMoveResult(
            reservation=_to_reservation_dto(
                reservation, target_room.number, totals.get(reservation.id)
            ),
            from_room_number=from_number,
            to_room_number=target_room.number,
            is_upgrade=upgrade,
            housekeeping_ticket=(
                _to_ticket_dto(hk_ticket, source_room.number)
                if hk_ticket is not None and source_room is not None
                else None
            ),
        )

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
    ) -> TicketDTO:
        normalized = room_number.strip()
        room = (
            await self._db.execute(
                select(Room).where(
                    Room.property_id == property_id,
                    Room.number == normalized,
                )
            )
        ).scalar_one_or_none()
        if room is None:
            raise PMSNotFoundError(f"Room {normalized} not found")

        ticket = ServiceTicket(
            property_id=property_id,
            room_id=room.id,
            department=department.value,
            priority=priority.value,
            summary=summary.strip()[:500],
            status=TicketStatus.OPEN.value,
            created_by=created_by,
        )
        self._db.add(ticket)
        await self._db.flush()
        if auto_commit:
            await self._db.commit()
            await self._db.refresh(ticket)
        return _to_ticket_dto(ticket, room.number)

    async def update_room_housekeeping(
        self,
        property_id: UUID,
        *,
        room_id: UUID,
        status: HousekeepingStatus,
        auto_commit: bool = True,
    ) -> RoomDTO:
        room = (
            await self._db.execute(
                select(Room).where(Room.id == room_id, Room.property_id == property_id)
            )
        ).scalar_one_or_none()
        if room is None:
            raise PMSNotFoundError("Room not found")

        room.housekeeping_status = status.value
        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        return await self.get_room_and_reservation(property_id, room.number)

    async def update_ticket_status(
        self,
        property_id: UUID,
        *,
        ticket_id: UUID,
        status: TicketStatus,
        auto_commit: bool = True,
    ) -> TicketDTO:
        ticket = (
            await self._db.execute(
                select(ServiceTicket)
                .options(selectinload(ServiceTicket.room))
                .where(
                    ServiceTicket.id == ticket_id,
                    ServiceTicket.property_id == property_id,
                )
            )
        ).scalar_one_or_none()
        if ticket is None:
            raise PMSNotFoundError("Service ticket not found")

        ticket.status = status.value
        await self._db.flush()
        if auto_commit:
            await self._db.commit()
        await self._db.refresh(ticket)
        return _to_ticket_dto(ticket, ticket.room.number)
