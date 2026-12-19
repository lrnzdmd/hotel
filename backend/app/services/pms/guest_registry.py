"""Guest registry (schede ospite) for the built-in Mini-PMS, with retention-based purge."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.copilot import AuditEvent
from app.models.enums import (
    GuestDocumentType,
    GuestRegistrationSource,
    ReservationStatus,
)
from app.models.pms import GuestRegistration, Reservation
from app.services.pms.base import (
    GuestRegistrationData,
    GuestRegistrationDTO,
    PMSConflictError,
    PMSNotFoundError,
)

# Fields the police registration (Alloggiati Web) needs for every guest...
_REQUIRED_ALL = (
    "sex",
    "birth_date",
    "birth_place",
    "birth_country",
    "citizenship",
)
# ...and, for the lead guest of the room (ospite singolo / capofamiglia / capogruppo),
# the identity document too.
_REQUIRED_PRIMARY = ("document_type", "document_number", "document_issuer")

_CLOSED_STATUSES = (ReservationStatus.CANCELLED.value, ReservationStatus.NO_SHOW.value)


def retention_days() -> int:
    return get_settings().guest_registration_retention_days


def _missing_fields(data: GuestRegistrationData) -> list[str]:
    required = _REQUIRED_ALL + (_REQUIRED_PRIMARY if data.is_primary else ())
    return [name for name in required if getattr(data, name) in (None, "")]


def _purge_after(res: Reservation) -> date:
    if res.status in _CLOSED_STATUSES:
        return date.today()
    return res.check_out + timedelta(days=retention_days())


def _to_data(row: GuestRegistration) -> GuestRegistrationData:
    return GuestRegistrationData(
        last_name=row.last_name,
        first_name=row.first_name,
        is_primary=row.is_primary,
        sex=row.sex,
        birth_date=row.birth_date,
        birth_place=row.birth_place,
        birth_country=row.birth_country,
        citizenship=row.citizenship,
        document_type=GuestDocumentType(row.document_type) if row.document_type else None,
        document_number=row.document_number,
        document_issuer=row.document_issuer,
        document_expiry=row.document_expiry,
        source=GuestRegistrationSource(row.source),
    )


def _to_dto(row: GuestRegistration, res: Reservation) -> GuestRegistrationDTO:
    data = _to_data(row)
    return GuestRegistrationDTO(
        id=row.id,
        reservation_id=row.reservation_id,
        data=data,
        missing_fields=_missing_fields(data),
        purge_after=_purge_after(res),
        created_at=row.created_at,
    )


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class GuestRegistryMixin:
    """Guest registry methods of MiniPMSAdapter (kept apart from the booking logic)."""

    _db: AsyncSession

    async def _reservation_in_property(
        self, property_id: UUID, reservation_id: UUID
    ) -> Reservation:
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
        return res

    async def _registrations(self, reservation_id: UUID) -> list[GuestRegistration]:
        rows = await self._db.execute(
            select(GuestRegistration)
            .where(GuestRegistration.reservation_id == reservation_id)
            .order_by(GuestRegistration.is_primary.desc(), GuestRegistration.created_at.asc())
        )
        return list(rows.scalars().all())

    async def list_guest_registrations(
        self, property_id: UUID, reservation_id: UUID
    ) -> list[GuestRegistrationDTO]:
        res = await self._reservation_in_property(property_id, reservation_id)
        return [_to_dto(row, res) for row in await self._registrations(res.id)]

    async def save_guest_registration(
        self,
        property_id: UUID,
        reservation_id: UUID,
        data: GuestRegistrationData,
        *,
        actor_user_id: UUID,
        guest_id: UUID | None = None,
    ) -> GuestRegistrationDTO:
        res = await self._reservation_in_property(property_id, reservation_id)
        if res.status in _CLOSED_STATUSES:
            raise PMSConflictError(
                "La prenotazione è cancellata o no show: non si registrano ospiti."
            )
        existing = await self._registrations(res.id)

        row: GuestRegistration | None = None
        if guest_id is not None:
            row = next((r for r in existing if r.id == guest_id), None)
            if row is None:
                raise PMSNotFoundError("Guest registration not found")
        elif len(existing) >= res.adults + res.children:
            raise PMSConflictError(
                f"Sono già registrati tutti gli ospiti della prenotazione "
                f"({res.adults + res.children}). Modifica una scheda esistente o aggiorna "
                "il numero di ospiti."
            )

        others = [r for r in existing if r is not row]
        # The first guest of a room is always the lead guest; there is only one lead guest.
        is_primary = data.is_primary or not any(r.is_primary for r in others)
        if is_primary:
            for other in others:
                other.is_primary = False

        values = {
            "is_primary": is_primary,
            "last_name": _clean(data.last_name) or "",
            "first_name": _clean(data.first_name) or "",
            "sex": data.sex,
            "birth_date": data.birth_date,
            "birth_place": _clean(data.birth_place),
            "birth_country": _clean(data.birth_country),
            "citizenship": _clean(data.citizenship),
            "document_type": data.document_type.value if data.document_type else None,
            "document_number": _clean(data.document_number),
            "document_issuer": _clean(data.document_issuer),
            "document_expiry": data.document_expiry,
            "source": data.source.value,
        }
        if not values["last_name"] or not values["first_name"]:
            raise PMSConflictError("Servono almeno nome e cognome dell'ospite.")
        if row is None:
            row = GuestRegistration(
                property_id=property_id,
                reservation_id=res.id,
                created_by=actor_user_id,
                **values,
            )
            self._db.add(row)
        else:
            for key, value in values.items():
                setattr(row, key, value)

        await self._db.flush()
        # No personal data in the audit trail: only who did what, on which booking.
        self._db.add(
            AuditEvent(
                property_id=property_id,
                actor_id=actor_user_id,
                event_type="pms.guest.registered" if guest_id is None else "pms.guest.updated",
                target_type="reservation",
                target_id=str(res.id),
                event_metadata={"source": data.source.value, "is_primary": is_primary},
            )
        )
        await self._db.commit()
        await self._db.refresh(row)
        return _to_dto(row, res)

    async def delete_guest_registration(
        self,
        property_id: UUID,
        reservation_id: UUID,
        guest_id: UUID,
        *,
        actor_user_id: UUID,
    ) -> None:
        res = await self._reservation_in_property(property_id, reservation_id)
        existing = await self._registrations(res.id)
        row = next((r for r in existing if r.id == guest_id), None)
        if row is None:
            raise PMSNotFoundError("Guest registration not found")
        await self._db.delete(row)
        if row.is_primary:
            successor = next((r for r in existing if r is not row), None)
            if successor is not None:
                successor.is_primary = True
        self._db.add(
            AuditEvent(
                property_id=property_id,
                actor_id=actor_user_id,
                event_type="pms.guest.deleted",
                target_type="reservation",
                target_id=str(res.id),
                event_metadata={},
            )
        )
        await self._db.commit()

    async def reservations_missing_registration(self, reservation_ids: list[UUID]) -> set[UUID]:
        if not reservation_ids:
            return set()
        registered = await self._db.execute(
            select(GuestRegistration.reservation_id)
            .where(GuestRegistration.reservation_id.in_(reservation_ids))
            .distinct()
        )
        return set(reservation_ids) - set(registered.scalars().all())


async def purge_expired_guest_registrations(
    db: AsyncSession, *, today: date | None = None, keep_days: int | None = None
) -> int:
    """Delete identity data whose retention period is over. Returns the number of rows."""
    today = today or date.today()
    keep_days = keep_days if keep_days is not None else retention_days()
    cutoff = today - timedelta(days=keep_days)

    expired = (
        await db.execute(
            select(GuestRegistration.id, GuestRegistration.property_id)
            .join(Reservation, Reservation.id == GuestRegistration.reservation_id)
            .where(
                or_(
                    Reservation.check_out <= cutoff,
                    Reservation.status.in_(_CLOSED_STATUSES),
                )
            )
        )
    ).all()
    if not expired:
        return 0

    await db.execute(
        delete(GuestRegistration).where(GuestRegistration.id.in_([row.id for row in expired]))
    )
    for property_id, count in Counter(row.property_id for row in expired).items():
        db.add(
            AuditEvent(
                property_id=property_id,
                actor_id=None,
                event_type="pms.guest.purged",
                target_type="guest_registrations",
                target_id=today.isoformat(),
                event_metadata={"count": count, "retention_days": keep_days},
            )
        )
    await db.commit()
    return len(expired)
