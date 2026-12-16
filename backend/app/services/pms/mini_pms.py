from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import (
    HousekeepingStatus,
    ReservationSource,
    ReservationStatus,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
    is_room_upgrade,
)
from app.models.pms import Reservation, Room, ServiceTicket
from app.services.pms.base import (
    PMSConflictError,
    PMSNotFoundError,
    PMSUpgradeApprovalRequiredError,
    ReservationDTO,
    RoomDTO,
    RoomMoveResult,
    TicketDTO,
)

ACTIVE_RESERVATION_STATUSES = (
    ReservationStatus.CHECKED_IN.value,
    ReservationStatus.CONFIRMED.value,
)


def _to_reservation_dto(res: Reservation, room_number: str | None) -> ReservationDTO:
    return ReservationDTO(
        id=res.id,
        property_id=res.property_id,
        guest_name=res.guest_name,
        room_id=res.room_id,
        room_number=room_number,
        check_in=res.check_in,
        check_out=res.check_out,
        source=ReservationSource(res.source),
        partner_name=res.partner_name,
        rate_plan=res.rate_plan,
        notes=res.notes,
        status=ReservationStatus(res.status),
        created_at=res.created_at,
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


class MiniPMSAdapter:
    """Built-in PostgreSQL Mini-PMS implementing the PMSAdapter protocol."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    def _is_postgres(self) -> bool:
        bind = self._db.get_bind()
        return bind is not None and bind.dialect.name == "postgresql"

    def _maybe_for_update[T](self, stmt: Select[T]) -> Select[T]:
        return stmt.with_for_update() if self._is_postgres() else stmt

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

        result: list[RoomDTO] = []
        for room in rooms:
            active_res = active_by_room.get(room.id)
            res_dto = _to_reservation_dto(active_res, room.number) if active_res else None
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
        active_res: Reservation | None = None
        for cand in candidates:
            if cand.status == ReservationStatus.CHECKED_IN.value:
                active_res = cand
                break
        if active_res is None and candidates:
            active_res = candidates[0]

        ticket_counts = await self._open_ticket_counts(property_id)
        return RoomDTO(
            id=room.id,
            property_id=room.property_id,
            number=room.number,
            floor=room.floor,
            category=RoomCategory(room.category),
            housekeeping_status=HousekeepingStatus(room.housekeeping_status),
            base_rate=room.base_rate,
            is_occupied=active_res is not None,
            active_reservation=_to_reservation_dto(active_res, room.number) if active_res else None,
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
        return [_to_reservation_dto(r, r.room.number if r.room else None) for r in rows]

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

        # Re-verify no conflicting reservation overlaps [check_in, check_out) inside the lock.
        conflict_stmt = select(Reservation.id).where(
            Reservation.property_id == property_id,
            Reservation.room_id == target_room.id,
            Reservation.id != reservation.id,
            Reservation.status.in_(ACTIVE_RESERVATION_STATUSES),
            Reservation.check_in < reservation.check_out,
            Reservation.check_out > reservation.check_in,
        )
        if (await self._db.execute(conflict_stmt)).scalar_one_or_none() is not None:
            raise PMSConflictError(
                f"Room {target_room.number} is already occupied or reserved for those dates"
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

        return RoomMoveResult(
            reservation=_to_reservation_dto(reservation, target_room.number),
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
    ) -> RoomDTO:
        room = (
            await self._db.execute(
                select(Room).where(Room.id == room_id, Room.property_id == property_id)
            )
        ).scalar_one_or_none()
        if room is None:
            raise PMSNotFoundError("Room not found")

        room.housekeeping_status = status.value
        await self._db.commit()
        return await self.get_room_and_reservation(property_id, room.number)

    async def update_ticket_status(
        self,
        property_id: UUID,
        *,
        ticket_id: UUID,
        status: TicketStatus,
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
        await self._db.commit()
        await self._db.refresh(ticket)
        return _to_ticket_dto(ticket, ticket.room.number)
