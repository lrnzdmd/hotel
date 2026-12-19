"""Executes a confirmed Human-in-the-Loop ActionProposal on the PMSAdapter.

Every PMS call runs with `auto_commit=False`: the caller (the confirm endpoint) commits the
PMS mutation, the proposal status and the audit event in one transaction.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.api.deps import PropertyContext
from app.models.copilot import ActionProposal
from app.models.enums import (
    ActionType,
    CardBrand,
    ChargeCategory,
    FolioEntryType,
    HousekeepingStatus,
    PaymentMethod,
    ReservationSource,
    ReservationStatus,
    Role,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)
from app.services.city_tax import CityTaxPolicy
from app.services.pms import FolioTransactionDTO, PMSAdapter


class UnsupportedActionError(Exception):
    pass


def _reservation_id(payload: dict[str, Any]) -> UUID:
    return UUID(str(payload["reservation_id"]))


async def _append_note(pms: PMSAdapter, ctx: PropertyContext, res_id: UUID, note: str) -> str:
    folio = await pms.get_reservation_folio(ctx.property_id, res_id)
    existing = (folio.reservation.notes or "").strip()
    stamp = date.today().isoformat()
    return f"{existing}\n[{stamp}] {note}".strip()


async def execute_action(
    proposal: ActionProposal, *, ctx: PropertyContext, pms: PMSAdapter
) -> dict[str, Any]:
    """Run the PMS mutation for `proposal` and return a JSON-serialisable result."""
    p = proposal.payload
    kind = ActionType(proposal.action_type)
    actor = ctx.user.id
    pid = ctx.property_id

    if kind in (ActionType.MOVE_GUEST_ROOM, ActionType.REQUEST_UPGRADE_APPROVAL):
        move = await pms.move_guest_room(
            pid,
            reservation_id=_reservation_id(p),
            target_room_number=str(p["target_room"]),
            reason=str(p.get("reason") or "Cambio camera da Desk Copilot"),
            actor_user_id=actor,
            allow_upgrade=proposal.requires_manager_approval and ctx.role == Role.MANAGER,
            auto_commit=False,
        )
        return {
            "reservation_id": str(move.reservation.id),
            "guest_name": move.reservation.guest_name,
            "from_room": move.from_room_number,
            "to_room": move.to_room_number,
            "is_upgrade": move.is_upgrade,
            "housekeeping_ticket_id": (
                str(move.housekeeping_ticket.id) if move.housekeeping_ticket else None
            ),
        }

    if kind == ActionType.CREATE_TICKET:
        ticket = await pms.create_service_ticket(
            pid,
            room_number=str(p["room_number"]),
            department=TicketDepartment(str(p["department"])),
            summary=str(p["summary"]),
            priority=TicketPriority(str(p.get("priority", TicketPriority.NORMAL.value))),
            created_by=actor,
            auto_commit=False,
        )
        return {
            "ticket_id": str(ticket.id),
            "room_number": ticket.room_number,
            "department": ticket.department.value,
            "priority": ticket.priority.value,
            "status": ticket.status.value,
        }

    if kind == ActionType.CHECK_IN:
        res = await pms.check_in_reservation(
            pid,
            _reservation_id(p),
            actor_user_id=actor,
            room_number=str(p["room_number"]) if p.get("room_number") else None,
            auto_commit=False,
        )
        return {"reservation_id": str(res.id), "room_number": res.room_number, "status": "in casa"}

    if kind == ActionType.CHECK_OUT:
        res = await pms.check_out_reservation(
            pid, _reservation_id(p), actor_user_id=actor, auto_commit=False
        )
        return {
            "reservation_id": str(res.id),
            "room_number": res.room_number,
            "balance_due": str(res.balance_due),
            "status": "partito",
        }

    if kind == ActionType.CREATE_RESERVATION:
        res = await pms.create_reservation(
            pid,
            guest_name=str(p["guest_name"]),
            check_in=date.fromisoformat(str(p["check_in"])),
            check_out=date.fromisoformat(str(p["check_out"])),
            room_number=str(p["room_number"]) if p.get("room_number") else None,
            guest_email=p.get("guest_email"),
            guest_phone=p.get("guest_phone"),
            adults=int(p.get("adults", 2)),
            children=int(p.get("children", 0)),
            source=ReservationSource(str(p.get("source", ReservationSource.DIRECT.value))),
            partner_name=p.get("partner_name"),
            nightly_rate=Decimal(str(p["nightly_rate"])) if p.get("nightly_rate") else None,
            notes=p.get("notes"),
            actor_user_id=actor,
            auto_commit=False,
        )
        return {"reservation_id": str(res.id), "room_number": res.room_number}

    if kind == ActionType.UPDATE_RESERVATION:
        return await _update_reservation(p, ctx=ctx, pms=pms)

    if kind in (ActionType.CANCEL_RESERVATION, ActionType.MARK_NO_SHOW):
        res_id = _reservation_id(p)
        is_no_show = kind == ActionType.MARK_NO_SHOW
        label = "No show" if is_no_show else "Cancellata"
        reason = str(p.get("reason") or "").strip()
        note = await _append_note(pms, ctx, res_id, f"{label}{': ' + reason if reason else ''}")
        res = await pms.update_reservation(
            pid,
            res_id,
            status=ReservationStatus.NO_SHOW if is_no_show else ReservationStatus.CANCELLED,
            notes=note,
            auto_commit=False,
        )
        return {"reservation_id": str(res.id), "status": res.status.value}

    if kind == ActionType.LATE_CHECKOUT:
        res_id = _reservation_id(p)
        fee = Decimal(str(p.get("fee") or "0"))
        note = await _append_note(
            pms, ctx, res_id, f"Late check-out concesso fino alle {p['until_time']}"
        )
        await pms.update_reservation(pid, res_id, notes=note, auto_commit=False)
        if fee > 0:
            await pms.post_folio_transaction(
                pid,
                res_id,
                entry_type=FolioEntryType.CHARGE,
                amount=fee,
                description=f"Late check-out fino alle {p['until_time']}",
                charge_category=ChargeCategory.LATE_CHECKOUT,
                actor_user_id=actor,
                auto_commit=False,
            )
        return {"reservation_id": str(res_id), "until_time": p["until_time"], "fee": str(fee)}

    if kind == ActionType.POST_FOLIO_CHARGE:
        entry = await pms.post_folio_transaction(
            pid,
            _reservation_id(p),
            entry_type=FolioEntryType.CHARGE,
            amount=Decimal(str(p["amount"])),
            description=str(p.get("description") or "Addebito"),
            charge_category=ChargeCategory(str(p["category"])),
            actor_user_id=actor,
            auto_commit=False,
        )
        return {"folio_entry_id": str(entry.id), "amount": str(entry.amount)}

    if kind == ActionType.RECORD_PAYMENT:
        method = PaymentMethod(str(p["method"]))
        brand = CardBrand(str(p["card_brand"])) if p.get("card_brand") else None
        entry = await pms.post_folio_transaction(
            pid,
            _reservation_id(p),
            entry_type=FolioEntryType.PAYMENT,
            amount=Decimal(str(p["amount"])),
            description=f"Incasso da Desk Copilot ({method.value})",
            payment_method=method,
            card_brand=brand,
            actor_user_id=actor,
            auto_commit=False,
        )
        return {"folio_entry_id": str(entry.id), "amount": str(entry.amount)}

    if kind == ActionType.FOLIO_ADJUSTMENT:
        entry = await pms.post_folio_adjustment(
            pid,
            _reservation_id(p),
            reason=str(p["reason"]),
            reverses_transaction_id=(
                UUID(str(p["reverses_transaction_id"]))
                if p.get("reverses_transaction_id")
                else None
            ),
            amount=Decimal(str(p["amount"])) if p.get("amount") else None,
            charge_category=ChargeCategory(str(p["category"])) if p.get("category") else None,
            actor_user_id=actor,
            auto_commit=False,
        )
        return {
            "transaction_id": str(entry.id),
            "entry_type": entry.entry_type.value,
            "amount": str(entry.amount),
        }

    if kind == ActionType.CLOSE_BUSINESS_DAY:
        closed = await pms.close_business_day(
            pid,
            date.fromisoformat(str(p["business_date"])),
            actor_user_id=actor,
            mark_no_shows=bool(p.get("mark_no_shows", True)),
            notes=str(p.get("notes") or "") or None,
            auto_commit=False,
        )
        return {
            "business_date": closed.audit.business_date.isoformat(),
            "marked_no_show": [r.guest_name for r in closed.marked_no_show],
            "total_payments": str(closed.audit.total_payments),
        }

    if kind == ActionType.UPDATE_HOUSEKEEPING:
        status = HousekeepingStatus(str(p["status"]))
        updated: list[str] = []
        for number in p.get("rooms") or []:
            room = await pms.get_room_and_reservation(pid, str(number))
            await pms.update_room_housekeeping(
                pid, room_id=room.id, status=status, auto_commit=False
            )
            updated.append(room.number)
        return {"rooms": updated, "status": status.value}

    if kind == ActionType.UPDATE_TICKET_STATUS:
        ticket = await pms.update_ticket_status(
            pid,
            ticket_id=UUID(str(p["ticket_id"])),
            status=TicketStatus(str(p["status"])),
            auto_commit=False,
        )
        return {"ticket_id": str(ticket.id), "status": ticket.status.value}

    raise UnsupportedActionError(proposal.action_type)


async def _update_reservation(
    p: dict[str, Any], *, ctx: PropertyContext, pms: PMSAdapter
) -> dict[str, Any]:
    pid = ctx.property_id
    res_id = _reservation_id(p)
    changes: dict[str, Any] = dict(p.get("changes") or {})
    kwargs: dict[str, Any] = {}
    for key in ("guest_name", "guest_email", "guest_phone", "adults", "children"):
        if key in changes:
            kwargs[key] = changes[key]
    if "check_in" in changes:
        kwargs["check_in"] = date.fromisoformat(str(changes["check_in"]))
    if "check_out" in changes:
        kwargs["check_out"] = date.fromisoformat(str(changes["check_out"]))
    if "nightly_rate" in changes:
        kwargs["nightly_rate"] = Decimal(str(changes["nightly_rate"]))
    if changes.get("add_note"):
        kwargs["notes"] = await _append_note(pms, ctx, res_id, str(changes["add_note"]))
    res = await pms.update_reservation(pid, res_id, auto_commit=False, **kwargs)

    extra_nights = int(p.get("extra_nights") or 0)
    posted: list[str] = []
    if extra_nights > 0:
        rate = Decimal(str(p.get("extra_nightly_rate") or res.nightly_rate))
        room_amount = rate * extra_nights
        await pms.post_folio_transaction(
            pid,
            res_id,
            entry_type=FolioEntryType.CHARGE,
            amount=room_amount,
            description=f"Prolungamento soggiorno +{extra_nights} notti (€{rate}/n)",
            charge_category=ChargeCategory.ROOM,
            actor_user_id=ctx.user.id,
            auto_commit=False,
        )
        posted.append(str(room_amount))
        adults = int(p.get("adults") or res.adults)
        policy = CityTaxPolicy.of(ctx.hotel_property, rate=res.city_tax_per_night)
        tax = policy.amount(adults, res.children, res.nights) - policy.amount(
            adults, res.children, res.nights - extra_nights
        )
        if tax > 0:
            await pms.post_folio_transaction(
                pid,
                res_id,
                entry_type=FolioEntryType.CHARGE,
                amount=tax,
                description=f"Tassa di soggiorno prolungamento ({adults} × {extra_nights})",
                charge_category=ChargeCategory.CITY_TAX,
                actor_user_id=ctx.user.id,
                auto_commit=False,
            )
            posted.append(str(tax))

    removed_nights = int(p.get("removed_nights") or 0)
    reversed_amounts: list[str] = []
    if removed_nights > 0:
        reason = f"Soggiorno accorciato di {removed_nights} notti"
        folio = await pms.get_reservation_folio(pid, res_id)
        room_total = Decimal(str(p.get("removed_nightly_rate") or "0")) * removed_nights
        # Proposals carry the exact tax to give back (max-nights cap, exempt children); older
        # ones only the per-night amount.
        tax_total = (
            Decimal(str(p["removed_city_tax_total"]))
            if p.get("removed_city_tax_total") is not None
            else Decimal(str(p.get("removed_city_tax") or "0")) * removed_nights
        )
        for category, total in (
            (ChargeCategory.ROOM, room_total),
            (ChargeCategory.CITY_TAX, tax_total),
        ):
            net = _net_in_category(folio.entries, category)
            amount = min(total, net)
            if amount <= 0:
                continue
            await pms.post_folio_adjustment(
                pid,
                res_id,
                reason=reason,
                amount=amount,
                charge_category=category,
                actor_user_id=ctx.user.id,
                auto_commit=False,
            )
            reversed_amounts.append(str(amount))
    return {
        "reservation_id": str(res.id),
        "check_in": res.check_in.isoformat(),
        "check_out": res.check_out.isoformat(),
        "extra_charges": posted,
        "reversed": reversed_amounts,
    }


def _net_in_category(entries: list[FolioTransactionDTO], category: ChargeCategory) -> Decimal:
    net = Decimal("0.00")
    for e in entries:
        if e.charge_category != category:
            continue
        if e.entry_type == FolioEntryType.CHARGE:
            net += e.amount
        elif e.entry_type == FolioEntryType.ADJUSTMENT:
            net -= e.amount
    return net
