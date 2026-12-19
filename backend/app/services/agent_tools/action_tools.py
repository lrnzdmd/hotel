"""Action agent tools: each one validates against the PMS and prepares a one-click
confirmation card (ActionProposal). Nothing changes until a human clicks Confirm; the
actual mutation happens in `app.services.action_executor` under the HITL endpoint."""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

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
    TicketPriority,
    TicketStatus,
    has_min_role,
    is_room_upgrade,
)
from app.services.agent_tools.common import (
    CATEGORY_IT,
    CHARGE_IT,
    DEPT_IT,
    HK_IT,
    PAYMENT_IT,
    TICKET_STATUS_IT,
    ChargeCategoryIn,
    GuestRef,
    HousekeepingStatusIn,
    LooseDate,
    Money,
    ReservationSourceIn,
    RoomCategoryIn,
    RoomNumber,
    TicketDepartmentIn,
    TicketPriorityIn,
    TicketStatusIn,
    ToolContext,
    ToolResult,
    ToolSpec,
    _fold,
    create_proposal,
    fail,
    money,
    normalize_room_number,
    parse_money,
    parse_payment_method,
    resolve_reservation,
)
from app.services.agent_tools.read_tools import ticket_ref
from app.services.city_tax import CityTaxPolicy
from app.services.pms import PMSNotFoundError, ReservationDTO, RoomDTO

NOT_CANCELLED = (
    ReservationStatus.CONFIRMED,
    ReservationStatus.CHECKED_IN,
    ReservationStatus.CHECKED_OUT,
)


def _free_rooms_hint(rooms: list[RoomDTO], *, limit: int = 10) -> str:
    if not rooms:
        return "Non ci sono camere libere per queste date."
    listed = ", ".join(f"{r.number} ({CATEGORY_IT[r.category]})" for r in rooms[:limit])
    return f"Camere disponibili: {listed}."


def _stay_tax(tc: ToolContext, res: ReservationDTO | None) -> CityTaxPolicy:
    """The hotel's Comune rules; an existing booking keeps the rate it was booked with."""
    return CityTaxPolicy.of(tc.ctx.hotel_property, rate=res.city_tax_per_night if res else None)


# --------------------------------------------------------------------------- room move


class ProposeRoomMoveArgs(BaseModel):
    target_room: RoomNumber | None = Field(
        default=None,
        description="Camera di destinazione; se omessa: prima libera e pulita stessa categoria",
    )
    from_room: RoomNumber | None = Field(default=None, description="Camera attuale dell'ospite")
    guest_name: str | None = Field(default=None, max_length=200)
    reservation_id: str | None = Field(default=None, max_length=64, description="Facoltativo")
    reason: str = Field(default="Richiesta del Front Desk", max_length=300)

    @model_validator(mode="after")
    def _needs_guest_reference(self) -> ProposeRoomMoveArgs:
        if not (self.from_room or (self.guest_name or "").strip() or self.reservation_id):
            raise ValueError("Indica almeno from_room (camera attuale) oppure guest_name.")
        return self


def _available_rooms_hint(available: list[RoomDTO], source_room: RoomDTO | None) -> str:
    if not available:
        return "Non ci sono camere libere e pulite per queste date."
    same = [r for r in available if source_room and r.category == source_room.category]
    others = [r for r in available if r not in same]
    parts: list[str] = []
    if same and source_room:
        cat = CATEGORY_IT[source_room.category]
        parts.append(f"stessa categoria ({cat}): " + ", ".join(r.number for r in same))
    if others:
        parts.append(
            "altre categorie: "
            + ", ".join(f"{r.number} ({CATEGORY_IT[r.category]})" for r in others[:8])
        )
    return "Camere libere e pulite per il soggiorno: " + "; ".join(parts) + "."


async def propose_room_move(args: ProposeRoomMoveArgs, tc: ToolContext) -> ToolResult:
    ref = GuestRef(
        guest_name=args.guest_name, room_number=args.from_room, reservation_id=args.reservation_id
    )
    reservation, error = await resolve_reservation(tc, ref)
    if reservation is None:
        return fail(error)

    source_room = (
        await tc.pms.get_room_and_reservation(tc.property_id, reservation.room_number)
        if reservation.room_number
        else None
    )
    available = [
        r
        for r in await tc.pms.find_available_rooms(
            tc.property_id,
            check_in=reservation.check_in,
            check_out=reservation.check_out,
            only_clean=True,
            exclude_reservation_id=reservation.id,
        )
        if source_room is None or r.number != source_room.number
    ]
    same_category = [
        r for r in available if source_room is None or r.category == source_room.category
    ]

    if args.target_room is None:
        if not same_category:
            cat = CATEGORY_IT[source_room.category] if source_room else "-"
            return fail(
                f"Nessuna camera {cat} libera e pulita per il soggiorno di "
                f"{reservation.guest_name}. " + _available_rooms_hint(available, source_room)
            )
        target = same_category[0]
    else:
        if reservation.room_number == args.target_room:
            return fail(f"{reservation.guest_name} è già in camera {args.target_room}.")
        picked = next((r for r in available if r.number == args.target_room), None)
        if picked is None:
            return fail(
                f"La camera {args.target_room} non esiste oppure non è libera e pulita per le "
                "date del soggiorno. " + _available_rooms_hint(available, source_room)
            )
        target = picked

    upgrade = (
        is_room_upgrade(source_room.category, target.category) if source_room is not None else False
    )
    from_label = source_room.number if source_room else "non assegnata"
    tgt_cat = CATEGORY_IT[target.category]
    if upgrade:
        src_cat = CATEGORY_IT[source_room.category] if source_room else "-"
        summary = (
            f"Richiesta approvazione Direzione: sposta {reservation.guest_name} da "
            f"{from_label} ({src_cat}) → {target.number} ({tgt_cat}) · Upgrade gratuito"
        )
    else:
        hk_note = f" · Avviso riassetto Housekeeping su {source_room.number}" if source_room else ""
        summary = (
            f"Sposta {reservation.guest_name} da {from_label} → {target.number} · "
            f"Categoria {tgt_cat}{hk_note}"
        )
    return await create_proposal(
        tc,
        action_type=(
            ActionType.REQUEST_UPGRADE_APPROVAL if upgrade else ActionType.MOVE_GUEST_ROOM
        ),
        payload={
            "reservation_id": str(reservation.id),
            "guest_name": reservation.guest_name,
            "from_room": from_label,
            "target_room": target.number,
            "from_category": source_room.category.value if source_room else None,
            "target_category": target.category.value,
            "reason": args.reason.strip(),
        },
        summary=summary,
        requires_manager_approval=upgrade,
    )


# --------------------------------------------------------------------------- service ticket


class ProposeServiceTicketArgs(BaseModel):
    room_number: RoomNumber
    department: TicketDepartmentIn
    summary: str = Field(min_length=3, max_length=400)
    priority: TicketPriorityIn = TicketPriority.NORMAL


async def propose_service_ticket(args: ProposeServiceTicketArgs, tc: ToolContext) -> ToolResult:
    room = await tc.pms.get_room_and_reservation(tc.property_id, args.room_number)
    priority = (
        "" if args.priority == TicketPriority.NORMAL else f" · priorità {args.priority.value}"
    )
    return await create_proposal(
        tc,
        action_type=ActionType.CREATE_TICKET,
        payload={
            "room_number": room.number,
            "department": args.department.value,
            "priority": args.priority.value,
            "summary": args.summary.strip(),
        },
        summary=(
            f"Apri ticket {DEPT_IT[args.department]} su camera {room.number}: "
            f"{args.summary.strip()}{priority}"
        ),
    )


# --------------------------------------------------------------------------- check-in / out


class ProposeCheckInArgs(GuestRef):
    assign_room: RoomNumber | None = Field(
        default=None, description="SOLO se l'operatore chiede una camera precisa"
    )


async def propose_check_in(args: ProposeCheckInArgs, tc: ToolContext) -> ToolResult:
    res, error = await resolve_reservation(tc, args, statuses=(ReservationStatus.CONFIRMED,))
    if res is None:
        return fail(error)
    if res.status != ReservationStatus.CONFIRMED:
        return fail(f"Check-in non possibile: la prenotazione di {res.guest_name} è {res.status}.")
    today = date.today()
    if res.check_in > today:
        return fail(
            f"L'arrivo di {res.guest_name} è previsto il {res.check_in.isoformat()}: per un "
            "arrivo anticipato modifica prima le date (propose_reservation_change)."
        )
    if res.check_out <= today:
        return fail(f"Il soggiorno di {res.guest_name} è già terminato ({res.check_out}).")

    ready = await tc.pms.find_available_rooms(
        tc.property_id,
        check_in=res.check_in,
        check_out=res.check_out,
        only_clean=True,
        exclude_reservation_id=res.id,
    )
    wanted = args.assign_room or res.room_number
    if args.assign_room and all(r.number != args.assign_room for r in ready):
        try:
            await tc.pms.get_room_and_reservation(tc.property_id, args.assign_room)
        except PMSNotFoundError:
            wanted = res.room_number  # invented room number: keep the booked room
    if wanted is None:
        if not ready:
            return fail("Nessuna camera libera e pulita disponibile per il check-in.")
        room = ready[0]
    else:
        found = next((r for r in ready if r.number == wanted), None)
        if found is None:
            info = await tc.pms.get_room_and_reservation(tc.property_id, wanted)
            status = HK_IT[info.housekeeping_status]
            return fail(
                f"La camera {wanted} non è pronta per il check-in (stato: {status}, oppure "
                "occupata). " + _free_rooms_hint(ready)
            )
        room = found

    changed = " (camera cambiata)" if res.room_number and res.room_number != room.number else ""
    return await create_proposal(
        tc,
        action_type=ActionType.CHECK_IN,
        payload={
            "reservation_id": str(res.id),
            "guest_name": res.guest_name,
            "room_number": room.number,
        },
        summary=(
            f"Check-in di {res.guest_name} in camera {room.number} "
            f"({CATEGORY_IT[room.category]}){changed} · {res.nights} notti, partenza "
            f"{res.check_out.isoformat()}"
        ),
    )


class ProposeCheckOutArgs(GuestRef):
    pass


async def propose_check_out(args: ProposeCheckOutArgs, tc: ToolContext) -> ToolResult:
    res, error = await resolve_reservation(tc, args, statuses=(ReservationStatus.CHECKED_IN,))
    if res is None:
        return fail(error)
    if res.status != ReservationStatus.CHECKED_IN:
        return fail(f"Check-out non possibile: {res.guest_name} non risulta in casa.")
    warnings: list[str] = []
    summary = f"Check-out di {res.guest_name} dalla camera {res.room_number}"
    if res.balance_due > 0:
        summary += f" · ATTENZIONE saldo da incassare {money(res.balance_due)}"
        warnings.append(
            f"Il conto ha un saldo aperto di {money(res.balance_due)}: registra prima il "
            "pagamento (propose_payment)."
        )
    else:
        summary += " · conto saldato"
    if res.check_out > date.today():
        summary += f" · partenza anticipata (prevista il {res.check_out.isoformat()})"
    summary += " · camera passa a 'da pulire'"
    return await create_proposal(
        tc,
        action_type=ActionType.CHECK_OUT,
        payload={
            "reservation_id": str(res.id),
            "guest_name": res.guest_name,
            "room_number": res.room_number,
            "balance_due": str(res.balance_due),
        },
        summary=summary,
        warnings=warnings,
    )


# --------------------------------------------------------------------------- reservations


class ProposeNewReservationArgs(BaseModel):
    guest_name: str = Field(min_length=2, max_length=200)
    check_in: LooseDate
    check_out: LooseDate | None = None
    nights: int | None = Field(default=None, ge=1, le=60, description="Alternativa a check_out")
    adults: int = Field(default=2, ge=1, le=10)
    children: int = Field(default=0, ge=0, le=10)
    category: RoomCategoryIn | None = None
    room_number: RoomNumber | None = None
    phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=1000)
    source: ReservationSourceIn = ReservationSource.DIRECT
    partner_name: str | None = Field(default=None, max_length=200)
    nightly_rate: Money | None = Field(default=None, description="Solo se concordata a voce")


async def propose_new_reservation(args: ProposeNewReservationArgs, tc: ToolContext) -> ToolResult:
    if args.check_in < date.today():
        return fail("La data di arrivo è nel passato.")
    check_out = args.check_out or args.check_in + timedelta(days=args.nights or 1)
    if check_out <= args.check_in:
        return fail("La data di partenza deve essere successiva a quella di arrivo.")
    nights = (check_out - args.check_in).days

    free = await tc.pms.find_available_rooms(
        tc.property_id, check_in=args.check_in, check_out=check_out, only_clean=False
    )
    if args.room_number:
        room = next((r for r in free if r.number == args.room_number), None)
        if room is None:
            return fail(
                f"La camera {args.room_number} non è libera dal {args.check_in} al {check_out}. "
                + _free_rooms_hint(free)
            )
    else:
        pool = [r for r in free if args.category is None or r.category == args.category]
        if not pool:
            cat = CATEGORY_IT[args.category] if args.category else ""
            return fail(
                f"Nessuna camera {cat} libera dal {args.check_in} al {check_out}. "
                + _free_rooms_hint(free)
            )
        room = pool[0]

    rate = args.nightly_rate or room.base_rate
    discounted = args.nightly_rate is not None and args.nightly_rate < room.base_rate
    total = rate * nights + _stay_tax(tc, None).amount(args.adults, args.children, nights)
    guests = f"{args.adults} adulti" + (f" + {args.children} bambini" if args.children else "")
    summary = (
        f"Nuova prenotazione: {args.guest_name.strip()} · camera {room.number} "
        f"({CATEGORY_IT[room.category]}) · {args.check_in.isoformat()} → {check_out.isoformat()} "
        f"({nights} notti) · {guests} · {money(rate)}/notte · totale stimato {money(total)}"
    )
    if discounted:
        summary += f" · tariffa scontata (listino {money(room.base_rate)}): serve la Direzione"
    return await create_proposal(
        tc,
        action_type=ActionType.CREATE_RESERVATION,
        payload={
            "guest_name": args.guest_name.strip(),
            "check_in": args.check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "room_number": room.number,
            "adults": args.adults,
            "children": args.children,
            "guest_phone": args.phone,
            "guest_email": args.email,
            "notes": args.notes,
            "source": args.source.value,
            "partner_name": args.partner_name,
            "nightly_rate": str(rate),
        },
        summary=summary,
        requires_manager_approval=discounted,
    )


class ProposeReservationChangeArgs(GuestRef):
    extra_nights: int | None = Field(
        default=None, ge=-30, le=30, description="Notti in più (+1) o in meno (-1)"
    )
    new_check_in: LooseDate | None = None
    new_check_out: LooseDate | None = None
    adults: int | None = Field(default=None, ge=1, le=10)
    children: int | None = Field(default=None, ge=0, le=10)
    phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=255)
    add_note: str | None = Field(default=None, max_length=500, description="Nota da aggiungere")
    new_guest_name: str | None = Field(default=None, max_length=200)
    nightly_rate: Money | None = None


async def propose_reservation_change(
    args: ProposeReservationChangeArgs, tc: ToolContext
) -> ToolResult:
    res, error = await resolve_reservation(tc, args)
    if res is None:
        return fail(error)

    changes: dict[str, Any] = {}
    parts: list[str] = []
    warnings: list[str] = []
    approval = False

    new_in = args.new_check_in or res.check_in
    new_out = args.new_check_out or res.check_out
    if args.extra_nights and not args.new_check_out:
        new_out = res.check_out + timedelta(days=args.extra_nights)
    if new_in != res.check_in and res.status == ReservationStatus.CHECKED_IN:
        return fail(f"{res.guest_name} è già in casa: non si può cambiare la data di arrivo.")
    if new_out <= new_in:
        return fail("La data di partenza deve essere successiva a quella di arrivo.")
    extra_nights = 0
    removed_city_tax = Decimal("0.00")
    if (new_in, new_out) != (res.check_in, res.check_out):
        if res.room_number:
            free = await tc.pms.find_available_rooms(
                tc.property_id,
                check_in=new_in,
                check_out=new_out,
                only_clean=False,
                exclude_reservation_id=res.id,
            )
            if all(r.number != res.room_number for r in free):
                return fail(
                    f"La camera {res.room_number} è occupata da altri ospiti per le nuove date. "
                    "Valuta un cambio camera. " + _free_rooms_hint(free)
                )
        changes["check_in"] = new_in.isoformat()
        changes["check_out"] = new_out.isoformat()
        new_nights = (new_out - new_in).days
        extra_nights = new_nights - res.nights
        parts.append(
            f"date {res.check_in.isoformat()}→{res.check_out.isoformat()} diventano "
            f"{new_in.isoformat()}→{new_out.isoformat()}"
        )
        if extra_nights > 0:
            rate = args.nightly_rate or res.nightly_rate
            adults = args.adults or res.adults
            tax = _stay_tax(tc, res)
            extra = rate * extra_nights + (
                tax.amount(adults, res.children, new_nights)
                - tax.amount(adults, res.children, res.nights)
            )
            parts.append(f"+{extra_nights} notti, addebito aggiuntivo {money(extra)}")
        elif extra_nights < 0:
            tax = _stay_tax(tc, res)
            removed_city_tax = tax.amount(res.adults, res.children, res.nights) - tax.amount(
                res.adults, res.children, new_nights
            )
            refund = res.nightly_rate * -extra_nights + removed_city_tax
            parts.append(f"{extra_nights} notti, storno automatico sul conto {money(refund)}")

    if args.adults is not None and args.adults != res.adults:
        changes["adults"] = args.adults
        parts.append(f"adulti {res.adults}→{args.adults}")
    if args.children is not None and args.children != res.children:
        changes["children"] = args.children
        parts.append(f"bambini {res.children}→{args.children}")
    if args.phone:
        changes["guest_phone"] = args.phone.strip()
        parts.append(f"telefono {args.phone.strip()}")
    if args.email:
        changes["guest_email"] = args.email.strip()
        parts.append(f"email {args.email.strip()}")
    if args.new_guest_name:
        changes["guest_name"] = args.new_guest_name.strip()
        parts.append(f"intestatario → {args.new_guest_name.strip()}")
    if args.nightly_rate is not None and args.nightly_rate != res.nightly_rate:
        changes["nightly_rate"] = str(args.nightly_rate)
        parts.append(f"tariffa {money(res.nightly_rate)}→{money(args.nightly_rate)}/notte")
        if args.nightly_rate < res.nightly_rate:
            approval = True
            parts.append("riduzione tariffa: serve la Direzione")
    if args.add_note:
        changes["add_note"] = args.add_note.strip()
        parts.append(f"nota: «{args.add_note.strip()}»")

    if not changes:
        return fail("Nessuna modifica indicata (date, ospiti, contatti, nota o tariffa).")

    return await create_proposal(
        tc,
        action_type=ActionType.UPDATE_RESERVATION,
        payload={
            "reservation_id": str(res.id),
            "guest_name": res.guest_name,
            "changes": changes,
            "extra_nights": max(extra_nights, 0),
            "extra_nightly_rate": str(args.nightly_rate or res.nightly_rate),
            "adults": args.adults or res.adults,
            "removed_nights": max(-extra_nights, 0),
            "removed_nightly_rate": str(res.nightly_rate),
            "removed_city_tax": str(res.city_tax_per_night * res.adults),
            "removed_city_tax_total": str(removed_city_tax),
        },
        summary=f"Modifica prenotazione {res.guest_name} (camera {res.room_number or '-'}): "
        + "; ".join(parts),
        requires_manager_approval=approval,
        warnings=warnings,
    )


def _parse_kind(value: Any) -> Any:
    if isinstance(value, str):
        folded = _fold(value).replace("-", " ").replace("_", " ")
        if "show" in folded or "non arrivat" in folded or "mancat" in folded:
            return "no_show"
        if "cancel" in folded or "annull" in folded or "disdett" in folded:
            return "cancel"
    return value


class ProposeCancellationArgs(GuestRef):
    kind: Annotated[Literal["cancel", "no_show"], BeforeValidator(_parse_kind)] = Field(
        default="cancel", description="cancel = cancellazione, no_show = ospite non arrivato"
    )
    reason: str = Field(default="", max_length=300)


async def propose_cancellation(args: ProposeCancellationArgs, tc: ToolContext) -> ToolResult:
    res, error = await resolve_reservation(tc, args, statuses=(ReservationStatus.CONFIRMED,))
    if res is None:
        return fail(error)
    if res.status != ReservationStatus.CONFIRMED:
        return fail(
            f"Non posso annullare: la prenotazione di {res.guest_name} è già "
            f"{res.status.value} (solo prenotazioni non ancora arrivate)."
        )
    warnings: list[str] = []
    if res.partner_name:
        warnings.append(
            f"Prenotazione tramite {res.partner_name}: verifica penali nel contratto "
            "(search_hotel_docs)."
        )
    if args.kind == "no_show":
        if res.check_in > date.today():
            return fail(
                f"L'arrivo di {res.guest_name} è previsto il {res.check_in.isoformat()}: "
                "non può ancora essere un no show."
            )
        action, label = ActionType.MARK_NO_SHOW, "Segna NO SHOW"
    else:
        action, label = ActionType.CANCEL_RESERVATION, "Cancella prenotazione"
    reason = f" · motivo: {args.reason.strip()}" if args.reason.strip() else ""
    return await create_proposal(
        tc,
        action_type=action,
        payload={
            "reservation_id": str(res.id),
            "guest_name": res.guest_name,
            "reason": args.reason.strip(),
        },
        summary=(
            f"{label}: {res.guest_name} · camera {res.room_number or '-'} · "
            f"{res.check_in.isoformat()} → {res.check_out.isoformat()}{reason}"
        ),
        warnings=warnings,
    )


_TIME_RE = re.compile(r"(\d{1,2})(?:[:.](\d{2}))?")


def _parse_time(value: Any) -> Any:
    if isinstance(value, int):
        return f"{value:02d}:00"
    if isinstance(value, str):
        match = _TIME_RE.search(value)
        if match:
            hour, minute = int(match.group(1)), int(match.group(2) or 0)
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                return f"{hour:02d}:{minute:02d}"
    return value


Fee = Annotated[Decimal, BeforeValidator(parse_money), Field(ge=0, le=1000)]


class ProposeLateCheckoutArgs(GuestRef):
    until_time: Annotated[str, BeforeValidator(_parse_time)] = Field(
        pattern=r"^\d{2}:\d{2}$", description="Orario di uscita, es. 14:00"
    )
    fee: Fee = Field(default=Decimal("0"), description="Supplemento in euro (0 = gratuito)")


async def propose_late_checkout(args: ProposeLateCheckoutArgs, tc: ToolContext) -> ToolResult:
    res, error = await resolve_reservation(tc, args)
    if res is None:
        return fail(error)
    warnings: list[str] = []
    if res.room_number:
        same_day = [
            r
            for r in await tc.pms.list_reservations(
                tc.property_id, status=ReservationStatus.CONFIRMED
            )
            if r.room_number == res.room_number and r.check_in == res.check_out and r.id != res.id
        ]
        if same_day:
            warnings.append(
                f"In camera {res.room_number} arriva {same_day[0].guest_name} lo stesso giorno: "
                "avvisa l'Housekeeping."
            )
    fee_text = f"supplemento {money(args.fee)}" if args.fee > 0 else "senza supplemento"
    return await create_proposal(
        tc,
        action_type=ActionType.LATE_CHECKOUT,
        payload={
            "reservation_id": str(res.id),
            "guest_name": res.guest_name,
            "room_number": res.room_number,
            "until_time": args.until_time,
            "fee": str(args.fee),
            "check_out": res.check_out.isoformat(),
        },
        summary=(
            f"Late check-out per {res.guest_name} (camera {res.room_number or '-'}) fino alle "
            f"{args.until_time} del {res.check_out.isoformat()} · {fee_text}"
            + (" · ATTENZIONE arrivo in stessa camera" if warnings else "")
        ),
        warnings=warnings,
    )


# --------------------------------------------------------------------------- folio


class ProposeFolioChargeArgs(GuestRef):
    amount: Money
    category: ChargeCategoryIn = ChargeCategory.OTHER
    description: str = Field(default="", max_length=300)


async def propose_folio_charge(args: ProposeFolioChargeArgs, tc: ToolContext) -> ToolResult:
    res, error = await resolve_reservation(
        tc, args, statuses=NOT_CANCELLED, hint_text=args.description
    )
    if res is None:
        return fail(error)
    if args.category == ChargeCategory.ROOM:
        return fail("Le notti si addebitano modificando la prenotazione, non a mano.")
    label = CHARGE_IT[args.category]
    description = args.description.strip() or label
    return await create_proposal(
        tc,
        action_type=ActionType.POST_FOLIO_CHARGE,
        payload={
            "reservation_id": str(res.id),
            "guest_name": res.guest_name,
            "amount": str(args.amount),
            "category": args.category.value,
            "description": description,
        },
        summary=(
            f"Addebito {label} {money(args.amount)} sul conto di {res.guest_name} "
            f"(camera {res.room_number or '-'}): {description}"
        ),
    )


def _parse_brand(value: Any) -> Any:
    if isinstance(value, str):
        folded = _fold(value)
        if "bancomat" in folded:
            return CardBrand.PAGOBANCOMAT
        if "master" in folded:
            return CardBrand.MASTERCARD
        if "american" in folded or "amex" in folded:
            return CardBrand.AMEX
        if "visa" in folded:
            return CardBrand.VISA
        return CardBrand.OTHER
    return value


_PAYMENT_WORDS = {
    "contanti": PaymentMethod.CASH,
    "carta": PaymentMethod.CARD,
    "bonifico": PaymentMethod.BANK_TRANSFER,
    "voucher": PaymentMethod.AGENCY_VOUCHER,
}


def _payment_word(value: Any) -> Any:
    """Show the model Italian words (it maps 'bancomat' to 'bank_transfer' otherwise)."""
    parsed = parse_payment_method(value)
    if isinstance(parsed, PaymentMethod):
        return next(word for word, method in _PAYMENT_WORDS.items() if method == parsed)
    return value


class ProposePaymentArgs(GuestRef):
    method: Annotated[
        Literal["contanti", "carta", "bonifico", "voucher"], BeforeValidator(_payment_word)
    ] = Field(description="carta = anche POS e bancomat")
    amount: Money | None = Field(default=None, description="Vuoto = intero saldo")
    card_brand: Annotated[CardBrand | None, BeforeValidator(_parse_brand)] = None

    @model_validator(mode="before")
    @classmethod
    def _bancomat_is_a_card(cls, data: Any) -> Any:
        if isinstance(data, dict) and "bancomat" in _fold(str(data.get("method", ""))):
            data = {**data, "card_brand": data.get("card_brand") or "pagobancomat"}
        return data


async def propose_payment(args: ProposePaymentArgs, tc: ToolContext) -> ToolResult:
    res, error = await resolve_reservation(tc, args, statuses=NOT_CANCELLED)
    if res is None:
        return fail(error)
    amount = args.amount or res.balance_due
    if amount <= 0:
        return fail(f"Il conto di {res.guest_name} è già saldato.")
    warnings: list[str] = []
    if amount > res.balance_due:
        warnings.append(f"Importo superiore al saldo aperto ({money(res.balance_due)}).")
    method = _PAYMENT_WORDS[args.method]
    brand = args.card_brand
    method_label = PAYMENT_IT[method]
    if brand is not None and method == PaymentMethod.CARD:
        method_label += f" {brand.value}"
    remaining = res.balance_due - amount
    rest = "conto saldato" if remaining <= 0 else f"resta da pagare {money(remaining)}"
    return await create_proposal(
        tc,
        action_type=ActionType.RECORD_PAYMENT,
        payload={
            "reservation_id": str(res.id),
            "guest_name": res.guest_name,
            "amount": str(amount),
            "method": method.value,
            "card_brand": brand.value if brand else None,
        },
        summary=(
            f"Incasso {money(amount)} in {method_label} da {res.guest_name} "
            f"(camera {res.room_number or '-'}) · {rest}"
        ),
        warnings=warnings,
    )


# --------------------------------------------------------------------------- housekeeping / tickets


def _split_rooms(value: Any) -> Any:
    if isinstance(value, str | int):
        parts = re.split(r"\s*[,;/]\s*|\s+e\s+|\s+and\s+", str(value).strip())
        return [p for p in parts if p.strip()]
    return value


class ProposeHousekeepingArgs(BaseModel):
    rooms: Annotated[list[RoomNumber], BeforeValidator(_split_rooms)] = Field(
        min_length=1, max_length=30, description="Una o più camere"
    )
    status: HousekeepingStatusIn
    note: str = Field(default="", max_length=300)


async def propose_housekeeping_update(args: ProposeHousekeepingArgs, tc: ToolContext) -> ToolResult:
    numbers: list[str] = []
    for raw in args.rooms:
        number = normalize_room_number(raw)
        room = await tc.pms.get_room_and_reservation(tc.property_id, number)
        if args.status == HousekeepingStatus.OUT_OF_ORDER and room.is_occupied:
            return fail(f"La camera {room.number} è occupata: non può andare fuori servizio.")
        if room.number not in numbers:
            numbers.append(room.number)
    label = "Camera" if len(numbers) == 1 else "Camere"
    note = f" · {args.note.strip()}" if args.note.strip() else ""
    return await create_proposal(
        tc,
        action_type=ActionType.UPDATE_HOUSEKEEPING,
        payload={"rooms": numbers, "status": args.status.value, "note": args.note.strip()},
        summary=f"{label} {', '.join(numbers)} → {HK_IT[args.status]}{note}",
    )


class ProposeTicketUpdateArgs(BaseModel):
    ticket_ref: str | None = Field(default=None, max_length=40, description="Codice segnalazione")
    room_number: RoomNumber | None = None
    department: TicketDepartmentIn | None = None
    status: TicketStatusIn = TicketStatus.DONE


async def propose_ticket_update(args: ProposeTicketUpdateArgs, tc: ToolContext) -> ToolResult:
    tickets = await tc.pms.list_tickets(tc.property_id)
    ref = (args.ticket_ref or "").strip().lower()
    if ref:
        candidates = [t for t in tickets if str(t.id).lower().startswith(ref)]
    else:
        if not args.room_number:
            return fail("Indica la camera o il codice della segnalazione.")
        candidates = [
            t
            for t in tickets
            if t.room_number == args.room_number
            and (args.department is None or t.department == args.department)
            and t.status != args.status
            and t.status != TicketStatus.DONE
        ]
    if not candidates:
        return fail("Nessuna segnalazione aperta corrisponde. Usa list_service_tickets.")
    if len(candidates) > 1:
        listed = "; ".join(
            f"{ticket_ref(t.id)}: camera {t.room_number}, {DEPT_IT[t.department]}, {t.summary}"
            for t in candidates[:6]
        )
        return fail(f"Più segnalazioni corrispondono, indica il codice (ticket_ref): {listed}")
    ticket = candidates[0]
    return await create_proposal(
        tc,
        action_type=ActionType.UPDATE_TICKET_STATUS,
        payload={
            "ticket_id": str(ticket.id),
            "room_number": ticket.room_number,
            "status": args.status.value,
        },
        summary=(
            f"Segnalazione {DEPT_IT[ticket.department]} camera {ticket.room_number} "
            f"(«{ticket.summary[:80]}») → {TICKET_STATUS_IT[args.status]}"
        ),
    )


# --------------------------------------------------------------------------- storni / sconti

_CATEGORY_ADAPTER: TypeAdapter[ChargeCategory] = TypeAdapter(ChargeCategoryIn)


def _parse_adjust_kind(value: Any) -> Any:
    if isinstance(value, str):
        folded = _fold(value)
        if any(w in folded for w in ("scont", "abbuon", "riduz", "omagg", "cortesia")):
            return "sconto"
        if any(w in folded for w in ("storn", "annull", "errat", "sbagl", "rimbors", "toglie")):
            return "storno"
    return value


def _parse_target(value: str) -> ChargeCategory | Literal["payment"] | None:
    folded = _fold(value).strip()
    if not folded:
        return None
    if any(w in folded for w in ("pagament", "incass", "versament")):
        return "payment"
    try:
        return _CATEGORY_ADAPTER.validate_python(value)
    except ValidationError:
        for category, label in CHARGE_IT.items():
            if _fold(label) in folded or category.value in folded:
                return category
    return None


class ProposeFolioAdjustmentArgs(GuestRef):
    kind: Annotated[Literal["storno", "sconto"], BeforeValidator(_parse_adjust_kind)] = Field(
        default="storno",
        description="storno = annulla una riga del conto sbagliata; sconto = riduzione/omaggio",
    )
    what: str = Field(
        default="",
        max_length=100,
        description="Cosa: minibar, colazione, camera, bar, spa, tassa di soggiorno o pagamento",
    )
    amount: Money | None = Field(default=None, description="Vuoto = tutta la riga")
    percent: float | None = Field(default=None, gt=0, le=100, description="Solo sconto, es. 10")
    reason: str = Field(default="", max_length=300, description="Motivo")


async def propose_folio_adjustment(args: ProposeFolioAdjustmentArgs, tc: ToolContext) -> ToolResult:
    res, error = await resolve_reservation(tc, args, statuses=NOT_CANCELLED, hint_text=args.reason)
    if res is None:
        return fail(error)
    folio = await tc.pms.get_reservation_folio(tc.property_id, res.id)
    target = _parse_target(args.what)
    reason = args.reason.strip() or tc.state.user_message.strip()[:200] or "Correzione conto"
    where = f"sul conto di {res.guest_name} (camera {res.room_number or '-'})"

    if args.kind == "sconto":
        if target == "payment":
            return fail("Uno sconto si applica agli addebiti, non ai pagamenti.")
        category = target or ChargeCategory.ROOM
        net = sum(
            (
                e.amount if e.entry_type == FolioEntryType.CHARGE else -e.amount
                for e in folio.entries
                if e.charge_category == category
                and e.entry_type in (FolioEntryType.CHARGE, FolioEntryType.ADJUSTMENT)
            ),
            Decimal("0.00"),
        )
        if net <= 0:
            return fail(
                f"Sul conto di {res.guest_name} non ci sono addebiti {CHARGE_IT[category]}."
            )
        if args.amount is not None:
            amount = args.amount
        elif args.percent is not None:
            amount = (net * Decimal(str(args.percent)) / 100).quantize(Decimal("0.01"))
        else:
            return fail("Indica l'importo o la percentuale dello sconto.")
        if amount > net:
            return fail(
                f"Lo sconto supera gli addebiti {CHARGE_IT[category]} del conto ({money(net)})."
            )
        approval = not has_min_role(tc.ctx.role, Role.BACK_OFFICE)
        return await create_proposal(
            tc,
            action_type=ActionType.FOLIO_ADJUSTMENT,
            payload={
                "reservation_id": str(res.id),
                "guest_name": res.guest_name,
                "amount": str(amount),
                "category": category.value,
                "reason": reason,
            },
            summary=(
                f"Sconto {CHARGE_IT[category]} {money(amount)} {where} · motivo: {reason}"
                + (" · serve la Direzione" if approval else "")
            ),
            requires_manager_approval=approval,
        )

    wanted_type = FolioEntryType.PAYMENT if target == "payment" else FolioEntryType.CHARGE
    lines = [
        e
        for e in folio.entries
        if e.entry_type == wanted_type
        and e.amount - e.reversed_amount > 0
        and (target in (None, "payment") or e.charge_category == target)
    ]
    if target is None:
        lines = [e for e in lines if e.charge_category != ChargeCategory.ROOM] or lines
    if args.amount is not None:
        exact = [e for e in lines if e.amount - e.reversed_amount == args.amount]
        lines = exact or [e for e in lines if e.amount - e.reversed_amount >= args.amount]
    if not lines:
        return fail(
            f"Non trovo sul conto di {res.guest_name} una riga da stornare"
            + (f" per «{args.what}»" if args.what else "")
            + ". Righe del conto: "
            + "; ".join(
                f"{e.description} {money(e.amount)}"
                for e in folio.entries
                if e.entry_type in (FolioEntryType.CHARGE, FolioEntryType.PAYMENT)
            )
        )
    if target is None and len({e.charge_category for e in lines}) > 1:
        return fail(
            "Quale riga devo stornare? Indica cosa (what): "
            + "; ".join(f"{e.description} {money(e.amount - e.reversed_amount)}" for e in lines)
        )
    line = max(lines, key=lambda e: e.posted_at)
    remaining = line.amount - line.reversed_amount
    amount = args.amount or remaining
    label = "pagamento" if wanted_type == FolioEntryType.PAYMENT else "addebito"
    partial = "" if amount == remaining else f" (parziale, riga da {money(remaining)})"
    return await create_proposal(
        tc,
        action_type=ActionType.FOLIO_ADJUSTMENT,
        payload={
            "reservation_id": str(res.id),
            "guest_name": res.guest_name,
            "reverses_transaction_id": str(line.id),
            "amount": str(amount),
            "reason": reason,
        },
        summary=(
            f"Storno {label} «{line.description}» {money(amount)}{partial} {where} · "
            f"motivo: {reason}"
        ),
    )


# --------------------------------------------------------------------------- chiusura giornata


class ProposeCloseDayArgs(BaseModel):
    day: LooseDate | None = None
    mark_no_shows: bool = Field(default=True, description="Segna no show gli arrivi non presentati")
    notes: str = Field(default="", max_length=500)


async def propose_close_day(args: ProposeCloseDayArgs, tc: ToolContext) -> ToolResult:
    day = args.day or date.today()
    if day > date.today():
        return fail("Non si può chiudere una giornata futura.")
    audit = await tc.pms.get_night_audit(tc.property_id, day)
    if audit.is_closed:
        return fail(
            f"La giornata del {day.isoformat()} è già stata chiusa"
            + (f" da {audit.closed_by_name}." if audit.closed_by_name else ".")
        )
    parts = [f"Chiusura giornata {day.isoformat()}", f"incassi {money(audit.total_payments)}"]
    if audit.pending_arrivals and args.mark_no_shows:
        names = ", ".join(r.guest_name for r in audit.pending_arrivals[:6])
        more = len(audit.pending_arrivals) - 6
        parts.append(
            f"{len(audit.pending_arrivals)} no show da segnare ({names}"
            + (f" e altri {more})" if more > 0 else ")")
        )
    elif audit.pending_arrivals:
        parts.append(f"{len(audit.pending_arrivals)} arrivi mancati lasciati aperti")
    warnings = [w for w in audit.warnings if "no show" not in w]
    return await create_proposal(
        tc,
        action_type=ActionType.CLOSE_BUSINESS_DAY,
        payload={
            "business_date": day.isoformat(),
            "mark_no_shows": args.mark_no_shows,
            "notes": args.notes.strip(),
        },
        summary=" · ".join(parts),
        warnings=warnings,
    )


ACTION_TOOLS: list[ToolSpec] = [
    ToolSpec(
        "propose_room_move",
        "Scheda per spostare un ospite in un'altra camera (cambio camera). Indica from_room e/o "
        "guest_name e la camera di destinazione presa da find_available_rooms (o omettila).",
        ProposeRoomMoveArgs,
        propose_room_move,
    ),
    ToolSpec(
        "propose_check_in",
        "Scheda per fare il check-in di un ospite in arrivo oggi (assegna la camera se manca).",
        ProposeCheckInArgs,
        propose_check_in,
    ),
    ToolSpec(
        "propose_check_out",
        "Scheda per il check-out (partenza) di un ospite in casa; segnala il saldo da pagare.",
        ProposeCheckOutArgs,
        propose_check_out,
    ),
    ToolSpec(
        "propose_new_reservation",
        "Scheda per una nuova prenotazione o walk-in (ospite senza prenotazione), con camera "
        "libera e prezzo calcolati dal sistema.",
        ProposeNewReservationArgs,
        propose_new_reservation,
    ),
    ToolSpec(
        "propose_reservation_change",
        "Scheda per modificare una prenotazione: prolungare o accorciare il soggiorno, cambiare "
        "date, numero ospiti, contatti, intestatario, tariffa o aggiungere una nota. Es. 'Rossi "
        "resta una notte in più' → guest_name='Rossi', extra_nights=1.",
        ProposeReservationChangeArgs,
        propose_reservation_change,
    ),
    ToolSpec(
        "propose_cancellation",
        "Scheda per cancellare una prenotazione (kind=cancel) o segnarla no show (kind=no_show).",
        ProposeCancellationArgs,
        propose_cancellation,
    ),
    ToolSpec(
        "propose_late_checkout",
        "Scheda per concedere un late check-out (uscita posticipata) con eventuale supplemento. "
        "Es. 'la 101 esce alle 14, 30 euro' → room_number='101', until_time='14:00', fee=30.",
        ProposeLateCheckoutArgs,
        propose_late_checkout,
    ),
    ToolSpec(
        "propose_folio_charge",
        "Scheda per addebitare un extra sul conto dell'ospite (minibar, bar/ristorante, spa, "
        "colazione, altro). Es. 'la 203 ha preso 2 birre dal minibar, 8 euro' → "
        "room_number='203', amount=8, category='minibar'.",
        ProposeFolioChargeArgs,
        propose_folio_charge,
    ),
    ToolSpec(
        "propose_payment",
        "Scheda per registrare un pagamento/incasso dell'ospite (contanti, carta, bonifico, "
        "voucher); senza importo incassa tutto il saldo. Es. 'Rossi paga in contanti' → "
        "guest_name='Rossi', method='cash'.",
        ProposePaymentArgs,
        propose_payment,
    ),
    ToolSpec(
        "propose_folio_adjustment",
        "Scheda per stornare una riga sbagliata del conto (kind=storno, es. minibar addebitato "
        "per errore, pagamento registrato male) o per fare uno sconto (kind=sconto, importo o "
        "percentuale). Es. 'storna il minibar della 203' → room_number='203', kind='storno', "
        "what='minibar'.",
        ProposeFolioAdjustmentArgs,
        propose_folio_adjustment,
    ),
    ToolSpec(
        "propose_close_day",
        "Scheda per la chiusura giornata (night audit): registra il report del giorno e segna "
        "no show gli arrivi non presentati. Prima mostra il riepilogo con get_night_audit.",
        ProposeCloseDayArgs,
        propose_close_day,
    ),
    ToolSpec(
        "propose_service_ticket",
        "Scheda per aprire una segnalazione Housekeeping o Manutenzione su una camera.",
        ProposeServiceTicketArgs,
        propose_service_ticket,
    ),
    ToolSpec(
        "propose_ticket_update",
        "Scheda per chiudere o aggiornare una segnalazione esistente (es. guasto riparato).",
        ProposeTicketUpdateArgs,
        propose_ticket_update,
    ),
    ToolSpec(
        "propose_housekeeping_update",
        "Scheda per cambiare lo stato pulizia di una o più camere (pulita, da pulire, in "
        "ispezione, fuori servizio).",
        ProposeHousekeepingArgs,
        propose_housekeeping_update,
    ),
]
