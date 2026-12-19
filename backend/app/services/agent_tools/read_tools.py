"""Read-only agent tools: executed immediately, they never change PMS state."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.models.copilot import ActionProposal
from app.models.enums import (
    ActionProposalStatus,
    DocumentCategory,
    FolioEntryType,
    ReservationStatus,
    Role,
    TicketStatus,
    has_min_role,
)
from app.services.agent_tools.common import (
    CATEGORY_IT,
    CHARGE_IT,
    DEPT_IT,
    HK_IT,
    PAYMENT_IT,
    TICKET_STATUS_IT,
    GuestRef,
    HousekeepingStatusIn,
    LooseDate,
    ReservationSourceIn,
    ReservationStatusIn,
    RoomCategoryIn,
    RoomNumber,
    TicketDepartmentIn,
    TicketStatusIn,
    ToolContext,
    ToolResult,
    ToolSpec,
    fail,
    format_untrusted_hits_for_llm,
    guest_name_matches,
    money,
    ok,
    reservation_brief,
    resolve_reservation,
    room_brief,
)
from app.services.analytics import get_property_analytics_overview
from app.services.city_tax import CityTaxPolicy
from app.services.pms import ReservationDTO
from app.services.search import hybrid_search_documents

WEEKDAYS_IT = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]


def _sees_money(tc: ToolContext) -> bool:
    return has_min_role(tc.ctx.role, Role.BACK_OFFICE)


def ticket_ref(ticket_id: object) -> str:
    return str(ticket_id)[:8]


# --------------------------------------------------------------------------- documents


class SearchHotelDocsArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    category: DocumentCategory | None = None
    include_expired: bool = False


async def search_hotel_docs(args: SearchHotelDocsArgs, tc: ToolContext) -> ToolResult:
    res = await hybrid_search_documents(
        tc.db,
        property_id=tc.property_id,
        user_role=tc.ctx.role,
        query=args.query,
        embedder=tc.embedder,
        category=args.category,
        include_expired=args.include_expired,
        limit=6,
    )
    tc.state.record_hits(res.hits)
    return True, format_untrusted_hits_for_llm(res.hits)


# --------------------------------------------------------------------------- rooms


class GetRoomAndReservationArgs(BaseModel):
    room_number: RoomNumber | None = Field(default=None, description="Numero camera")
    guest_name: str | None = Field(default=None, max_length=200, description="Oppure nome ospite")

    @model_validator(mode="after")
    def _needs_room_or_guest(self) -> GetRoomAndReservationArgs:
        # Models often put a guest name in room_number: treat letters-only input as a name.
        if self.room_number and not any(ch.isdigit() for ch in self.room_number):
            self.guest_name = self.guest_name or self.room_number
            self.room_number = None
        if not (self.room_number or (self.guest_name or "").strip()):
            raise ValueError("Indica room_number oppure guest_name.")
        return self


async def get_room_and_reservation(args: GetRoomAndReservationArgs, tc: ToolContext) -> ToolResult:
    if args.room_number:
        room = await tc.pms.get_room_and_reservation(tc.property_id, args.room_number)
        data = room_brief(room)
        data["guest"] = (
            reservation_brief(room.active_reservation, with_notes=True, with_money=_sees_money(tc))
            if room.active_reservation
            else None
        )
        return ok(data)

    query = args.guest_name or ""
    matches = [
        r
        for r in await tc.pms.list_reservations(tc.property_id)
        if r.status in (ReservationStatus.CHECKED_IN, ReservationStatus.CONFIRMED)
        and guest_name_matches(query, r.guest_name)
    ]
    if not matches:
        return fail(f"Nessuna prenotazione attiva trovata a nome '{query.strip()}'.")
    return ok(
        {
            "guest_matches": [
                reservation_brief(r, with_notes=True, with_money=_sees_money(tc))
                for r in matches[:5]
            ]
        }
    )


class FindAvailableRoomsArgs(BaseModel):
    check_in: LooseDate
    check_out: LooseDate | None = None
    category: RoomCategoryIn | None = None
    adults: int = Field(default=2, ge=1, le=10)
    only_clean: bool = Field(default=False, description="true solo per assegnare subito la camera")


async def find_available_rooms(args: FindAvailableRoomsArgs, tc: ToolContext) -> ToolResult:
    check_out = args.check_out or args.check_in + timedelta(days=1)
    if check_out <= args.check_in:
        return fail("La data di partenza deve essere successiva a quella di arrivo.")
    rooms = await tc.pms.find_available_rooms(
        tc.property_id,
        check_in=args.check_in,
        check_out=check_out,
        category=args.category,
        only_clean=args.only_clean,
    )
    nights = (check_out - args.check_in).days
    tax_policy = CityTaxPolicy.of(tc.ctx.hotel_property)
    city_tax = tax_policy.amount(args.adults, 0, nights)
    by_category = Counter(CATEGORY_IT[r.category] for r in rooms)
    return ok(
        {
            "check_in": args.check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "nights": nights,
            "free_rooms_total": len(rooms),
            "free_by_category": dict(by_category),
            "rooms": [
                {
                    **room_brief(r),
                    "rate_per_night": money(r.base_rate),
                    "estimated_total": money(r.base_rate * nights + city_tax),
                }
                for r in rooms[:15]
            ],
            "price_note": (
                f"Totale indicativo = tariffa base × {nights} notti + tassa di soggiorno "
                f"{money(tax_policy.rate)} a persona a notte"
                + (f" (massimo {tax_policy.max_nights} notti)." if tax_policy.max_nights else ".")
            ),
        }
    )


class ListRoomsArgs(BaseModel):
    housekeeping_status: HousekeepingStatusIn | None = None
    category: RoomCategoryIn | None = None
    floor: int | None = Field(default=None, ge=-2, le=100)
    only_free: bool = False


async def list_rooms(args: ListRoomsArgs, tc: ToolContext) -> ToolResult:
    rooms = await tc.pms.list_rooms(tc.property_id)
    selected = [
        r
        for r in rooms
        if (args.housekeeping_status is None or r.housekeeping_status == args.housekeeping_status)
        and (args.category is None or r.category == args.category)
        and (args.floor is None or r.floor == args.floor)
        and (not args.only_free or not r.is_occupied)
    ]
    summary = Counter(HK_IT[r.housekeeping_status] for r in rooms)
    return ok(
        {
            "count": len(selected),
            "rooms": [
                {
                    **room_brief(r),
                    "guest": r.active_reservation.guest_name if r.active_reservation else None,
                }
                for r in selected[:40]
            ],
            "hotel_housekeeping_summary": dict(summary),
        }
    )


# --------------------------------------------------------------------------- front office


class DayOverviewArgs(BaseModel):
    day: LooseDate | None = None


async def get_day_overview(args: DayOverviewArgs, tc: ToolContext) -> ToolResult:
    dto = await tc.pms.get_front_desk_today(tc.property_id, target_date=args.day)
    pending_arrivals = [r for r in dto.arrivals if r.status == ReservationStatus.CONFIRMED]
    pending_departures = [r for r in dto.departures if r.status == ReservationStatus.CHECKED_IN]
    staying_tonight = [r for r in dto.in_house if r.check_out > dto.business_date]
    data: dict[str, Any] = {
        "date": dto.business_date.isoformat(),
        "weekday": WEEKDAYS_IT[dto.business_date.weekday()],
        "arrivals_count": len(dto.arrivals),
        "arrivals_still_expected": len(pending_arrivals),
        "arrivals": [reservation_brief(r, with_notes=True) for r in dto.arrivals],
        "departures_count": len(dto.departures),
        "departures_still_to_check_out": len(pending_departures),
        "departures": [
            {**reservation_brief(r), "balance_due": money(r.balance_due)} for r in dto.departures
        ],
        "in_house_guests": len(dto.in_house),
        "in_house": [
            {
                "guest_name": r.guest_name,
                "room": r.room_number,
                "check_out": r.check_out.isoformat(),
            }
            for r in dto.in_house
        ],
        "staying_tonight": len(staying_tonight),
        "rooms_total": dto.total_rooms,
        "rooms_occupied": dto.occupied_rooms,
        "occupancy_pct": dto.occupancy_pct,
        "free_rooms": dto.total_rooms - dto.occupied_rooms,
    }
    if dto.business_date == date.today():
        data["free_and_clean_now"] = dto.available_clean_rooms
    if _sees_money(tc):
        data["adr"] = money(dto.adr_today)
        data["revpar"] = money(dto.revpar_today)
        data["expected_room_revenue"] = money(dto.expected_room_revenue_today)
    return ok(data)


class SearchReservationsArgs(BaseModel):
    guest_name: str | None = Field(default=None, max_length=200)
    status: ReservationStatusIn | None = None
    arrival_from: LooseDate | None = None
    arrival_to: LooseDate | None = None
    staying_on: LooseDate | None = None
    source: ReservationSourceIn | None = None
    partner_name: str | None = Field(default=None, max_length=200, description="Agenzia/azienda")


async def search_reservations(args: SearchReservationsArgs, tc: ToolContext) -> ToolResult:
    rows = await tc.pms.list_reservations(tc.property_id, status=args.status)
    partner = (args.partner_name or "").strip()

    def matches(r: ReservationDTO, *, use_dates: bool) -> bool:
        dates_ok = not use_dates or (
            (args.arrival_from is None or r.check_in >= args.arrival_from)
            and (args.arrival_to is None or r.check_in <= args.arrival_to)
            and (args.staying_on is None or r.check_in <= args.staying_on < r.check_out)
        )
        return (
            dates_ok
            and (not args.guest_name or guest_name_matches(args.guest_name, r.guest_name))
            and (args.source is None or r.source == args.source)
            and (not partner or guest_name_matches(partner, r.partner_name or ""))
        )

    found = [r for r in rows if matches(r, use_dates=True)]
    note = None
    if not found and args.guest_name:
        # Models over-constrain dates ("arrival today") for a guest who arrived yesterday.
        found = [r for r in rows if matches(r, use_dates=False)]
        if found:
            note = "Nessun risultato con quei filtri di data: ecco tutte le prenotazioni del nome."
    return ok(
        {
            "note": note,
            "count": len(found),
            "reservations": [reservation_brief(r, with_money=_sees_money(tc)) for r in found[:20]],
            "truncated": len(found) > 20,
        }
    )


class ReservationDetailsArgs(GuestRef):
    pass


async def get_reservation_details(args: ReservationDetailsArgs, tc: ToolContext) -> ToolResult:
    if not args.has_reference():
        return fail("Indica il nome dell'ospite oppure il numero di camera.")
    res, error = await resolve_reservation(tc, args, statuses=tuple(ReservationStatus))
    if res is None:
        return fail(error)
    folio = await tc.pms.get_reservation_folio(tc.property_id, res.id)
    detail = reservation_brief(folio.reservation, with_contacts=True, with_notes=True)
    detail["rate_plan"] = folio.reservation.rate_plan
    detail["nightly_rate"] = money(folio.reservation.nightly_rate)
    detail["account"] = {
        "total_charges": money(folio.reservation.total_charges),
        "total_paid": money(folio.reservation.total_paid),
        "balance_due": money(folio.reservation.balance_due),
        "entries": [
            {
                "date": e.posted_at.date().isoformat(),
                "type": FOLIO_TYPE_IT[e.entry_type],
                "what": (
                    CHARGE_IT[e.charge_category]
                    if e.charge_category
                    else PAYMENT_IT[e.payment_method]
                    if e.payment_method
                    else ""
                ),
                "description": e.description,
                "amount": money(e.amount),
                **({"reason": e.reason} if e.reason else {}),
                **({"already_reversed": money(e.reversed_amount)} if e.reversed_amount else {}),
            }
            for e in folio.entries[-20:]
        ],
    }
    return ok(detail)


class OccupancyForecastArgs(BaseModel):
    start_date: LooseDate | None = None
    days: int = Field(default=7, ge=1, le=31)


async def get_occupancy_forecast(args: OccupancyForecastArgs, tc: ToolContext) -> ToolResult:
    start = args.start_date or date.today()
    cal = await tc.pms.get_occupancy_calendar(tc.property_id, start_date=start, days=args.days)
    room_cat = {r.number: r.category for r in cal.rooms}
    category_totals = Counter(CATEGORY_IT[r.category] for r in cal.rooms)
    out_of_order = sum(1 for r in cal.rooms if r.housekeeping_status.value == "out_of_order")
    active = cal.reservations  # already excludes cancelled and no-show bookings
    days: list[dict[str, Any]] = []
    for d in cal.daily_occupancy:
        staying = [r for r in active if r.check_in <= d.stay_date < r.check_out]
        used_by_cat = Counter(
            CATEGORY_IT[room_cat[r.room_number]]
            for r in staying
            if r.room_number and r.room_number in room_cat
        )
        day: dict[str, Any] = {
            "date": d.stay_date.isoformat(),
            "weekday": WEEKDAYS_IT[d.stay_date.weekday()],
            "occupied": d.occupied_rooms,
            "free": d.total_rooms - d.occupied_rooms,
            "occupancy_pct": d.occupancy_pct,
            "arrivals": sum(1 for r in active if r.check_in == d.stay_date),
            "departures": sum(1 for r in active if r.check_out == d.stay_date),
            "free_by_category": {
                cat: total - used_by_cat.get(cat, 0) for cat, total in category_totals.items()
            },
        }
        if _sees_money(tc):
            day["room_revenue"] = money(d.room_revenue)
        days.append(day)
    return ok({"rooms_total": len(cal.rooms), "out_of_order_rooms": out_of_order, "days": days})


# --------------------------------------------------------------------------- operations


class ListTicketsArgs(BaseModel):
    status: TicketStatusIn | None = Field(default=None, description="Default: aperte e in corso")
    department: TicketDepartmentIn | None = None
    room_number: RoomNumber | None = None


async def list_service_tickets(args: ListTicketsArgs, tc: ToolContext) -> ToolResult:
    tickets = await tc.pms.list_tickets(
        tc.property_id, status=args.status, department=args.department
    )
    if args.status is None:
        tickets = [t for t in tickets if t.status != TicketStatus.DONE]
    if args.room_number:
        tickets = [t for t in tickets if t.room_number == args.room_number]
    return ok(
        {
            "count": len(tickets),
            "tickets": [
                {
                    "ticket_ref": ticket_ref(t.id),
                    "room": t.room_number,
                    "department": DEPT_IT[t.department],
                    "priority": t.priority.value,
                    "status": TICKET_STATUS_IT[t.status],
                    "summary": t.summary,
                    "opened": t.created_at.date().isoformat(),
                }
                for t in tickets[:30]
            ],
        }
    )


class NoArgs(BaseModel):
    pass


async def list_pending_actions(_args: NoArgs, tc: ToolContext) -> ToolResult:
    stmt = select(ActionProposal).where(
        ActionProposal.property_id == tc.property_id,
        ActionProposal.status.in_(
            [ActionProposalStatus.PROPOSED.value, ActionProposalStatus.PENDING_APPROVAL.value]
        ),
    )
    if tc.ctx.role != Role.MANAGER:
        stmt = stmt.where(ActionProposal.proposed_by == tc.ctx.user.id)
    rows = (
        (await tc.db.execute(stmt.order_by(ActionProposal.created_at.desc()).limit(15)))
        .scalars()
        .all()
    )
    return ok(
        {
            "count": len(rows),
            "pending": [
                {
                    "summary": p.summary_text,
                    "waiting_for": (
                        "approvazione Direzione"
                        if p.status == ActionProposalStatus.PENDING_APPROVAL.value
                        else "conferma operatore"
                    ),
                    "created": p.created_at.isoformat(timespec="minutes"),
                }
                for p in rows
            ],
        }
    )


# --------------------------------------------------------------------------- management


class PeriodArgs(BaseModel):
    days: int = Field(default=30, ge=1, le=365, description="Giorni passati da analizzare")


async def get_revenue_summary(args: PeriodArgs, tc: ToolContext) -> ToolResult:
    s = await tc.pms.get_revenue_summary(tc.property_id, days=args.days)
    return ok(
        {
            "period": f"{s.start_date.isoformat()} → {s.end_date.isoformat()}",
            "room_revenue": money(s.total_room_revenue),
            "extras_revenue": money(s.total_extras_revenue),
            "city_tax": money(s.total_city_tax),
            "collected": money(s.total_collected),
            "open_balance": money(s.open_balance),
            "occupancy_pct": s.occupancy_pct,
            "room_nights_sold": s.occupied_room_nights,
            "adr": money(s.adr),
            "revpar": money(s.revpar),
            "payments_by_method": {p.label: money(p.total_amount) for p in s.payments_by_method},
            "by_channel": [
                {
                    "channel": c.label,
                    "reservations": c.reservation_count,
                    "room_nights": c.room_nights,
                    "revenue": money(c.room_revenue),
                    "adr": money(c.adr),
                }
                for c in s.revenue_by_source
            ],
        }
    )


async def get_management_insights(args: PeriodArgs, tc: ToolContext) -> ToolResult:
    overview = await get_property_analytics_overview(
        tc.db, hotel_property=tc.ctx.hotel_property, days=args.days
    )
    data = overview.model_dump(mode="json")
    data["sop_gaps"] = data.get("sop_gaps", [])[:8]
    data["note"] = (
        "Dati aggregati e anonimi (Art. 4 Statuto dei Lavoratori): nessun dato per persona."
    )
    return ok(data)


FOLIO_TYPE_IT: dict[FolioEntryType, str] = {
    FolioEntryType.CHARGE: "addebito",
    FolioEntryType.PAYMENT: "pagamento",
    FolioEntryType.ADJUSTMENT: "storno/sconto",
    FolioEntryType.REFUND: "storno pagamento",
}


class NightAuditArgs(BaseModel):
    day: LooseDate | None = None


async def get_night_audit(args: NightAuditArgs, tc: ToolContext) -> ToolResult:
    day = args.day or date.today()
    audit = await tc.pms.get_night_audit(tc.property_id, day)
    data: dict[str, Any] = {
        "date": day.isoformat(),
        "weekday": WEEKDAYS_IT[day.weekday()],
        "in_short": (
            f"{len(audit.pending_arrivals)} arrivi mancati, "
            f"{len(audit.pending_departures)} ospiti ancora in casa oltre la partenza, "
            f"{len(audit.unpaid_departures)} partiti con conto da saldare, "
            f"{len(audit.adjustments)} storni/sconti, incassi {money(audit.total_payments)}"
        ),
        "day_closed": audit.is_closed,
        "occupancy": f"{audit.occupied_rooms}/{audit.total_rooms} camere ({audit.occupancy_pct}%)",
        "arrivals": f"{audit.arrivals_checked_in} arrivati su {audit.arrivals_expected}",
        "departures": f"{audit.departures_checked_out} partiti su {audit.departures_expected}",
        "missing_arrivals_no_show_candidates": [
            {"guest_name": r.guest_name, "room": r.room_number, "check_in": r.check_in.isoformat()}
            for r in audit.pending_arrivals
        ],
        "still_in_house_after_departure_date": [
            {
                "guest_name": r.guest_name,
                "room": r.room_number,
                "check_out": r.check_out.isoformat(),
            }
            for r in audit.pending_departures
        ],
        "departed_with_unpaid_bill": [
            {"guest_name": r.guest_name, "balance_due": money(r.balance_due)}
            for r in audit.unpaid_departures[:10]
        ],
        "payments_today": {p.label: money(p.total_amount) for p in audit.payments_by_method},
        "total_payments": money(audit.total_payments),
        "charges_today": {c.label: money(c.total_amount) for c in audit.charges_by_category},
        "storni_and_discounts": [
            {
                "guest_name": a.guest_name,
                "amount": money(a.amount),
                "what": a.description,
                "reason": a.reason,
                "by": a.posted_by_name,
            }
            for a in audit.adjustments
        ],
        "dirty_rooms": audit.dirty_rooms,
        "open_tickets": audit.open_tickets,
        "warnings": audit.warnings,
        "what_closing_does": (
            "Alla chiusura SOLO gli arrivi mancati diventano no show. Gli ospiti ancora in casa "
            "restano in casa: per loro serve un check-out o un prolungamento."
        ),
    }
    if audit.is_closed:
        data["closed_by"] = audit.closed_by_name
    return ok(data)


READ_TOOLS: list[ToolSpec] = [
    ToolSpec(
        "search_hotel_docs",
        "Cerca nelle SOP/procedure interne e nei contratti con agenzie e aziende.",
        SearchHotelDocsArgs,
        search_hotel_docs,
        uses_pms=False,
    ),
    ToolSpec(
        "get_day_overview",
        "Situazione di un giorno: arrivi (check-in previsti), partenze (check-out), ospiti in "
        "casa, occupazione, camere libere e pulite. Usalo per 'quanti arrivi oggi', 'chi parte "
        "domani', 'quanti ospiti abbiamo', 'camere libere domenica' (day='domenica').",
        DayOverviewArgs,
        get_day_overview,
    ),
    ToolSpec(
        "search_reservations",
        "Cerca prenotazioni per nome, stato (confirmed, checked_in, checked_out, cancelled, "
        "no_show), date di arrivo, notte di soggiorno, canale o agenzia.",
        SearchReservationsArgs,
        search_reservations,
    ),
    ToolSpec(
        "get_reservation_details",
        "Dettaglio di una prenotazione: contatti, note, tariffa e conto/folio dell'ospite "
        "(addebiti, pagamenti, saldo da pagare).",
        ReservationDetailsArgs,
        get_reservation_details,
    ),
    ToolSpec(
        "get_room_and_reservation",
        "Stato di una camera (pulizia, categoria) e chi c'è dentro oggi; oppure in che camera è "
        "un ospite (guest_name).",
        GetRoomAndReservationArgs,
        get_room_and_reservation,
    ),
    ToolSpec(
        "find_available_rooms",
        "Camere libere per un periodo con prezzo indicativo (preventivo). only_clean=true solo "
        "per assegnare una camera subito.",
        FindAvailableRoomsArgs,
        find_available_rooms,
    ),
    ToolSpec(
        "get_occupancy_forecast",
        "Occupazione prevista giorno per giorno (fino a 31 giorni): camere occupate/libere per "
        "categoria, arrivi e partenze. Per 'siamo pieni sabato?', 'com'è il weekend?'.",
        OccupancyForecastArgs,
        get_occupancy_forecast,
    ),
    ToolSpec(
        "list_rooms",
        "Elenco camere filtrato per stato pulizia (clean, dirty, inspecting, out_of_order), "
        "categoria, piano o solo libere. Per 'camere da pulire', 'camere fuori servizio'.",
        ListRoomsArgs,
        list_rooms,
    ),
    ToolSpec(
        "list_service_tickets",
        "Segnalazioni Housekeeping/Manutenzione (di default quelle aperte), anche per camera.",
        ListTicketsArgs,
        list_service_tickets,
    ),
    ToolSpec(
        "list_pending_actions",
        "Schede di azione proposte e non ancora confermate o in attesa della Direzione.",
        NoArgs,
        list_pending_actions,
        uses_pms=False,
    ),
    ToolSpec(
        "get_night_audit",
        "Chiusura giornata / night audit: arrivi mancati (possibili no show), ospiti non ancora "
        "partiti, conti non saldati, incassi del giorno per metodo (quadratura cassa/POS), "
        "storni e sconti del giorno, se la giornata è già chiusa.",
        NightAuditArgs,
        get_night_audit,
    ),
    ToolSpec(
        "get_revenue_summary",
        "Ricavi del periodo: incassi, ADR, RevPAR, occupazione, metodi di pagamento, canali.",
        PeriodArgs,
        get_revenue_summary,
        min_role=Role.BACK_OFFICE,
    ),
    ToolSpec(
        "get_management_insights",
        "Statistiche aggregate per la Direzione: domande senza risposta nelle SOP, azioni, "
        "segnalazioni per reparto, contratti in scadenza.",
        PeriodArgs,
        get_management_insights,
        min_role=Role.MANAGER,
        uses_pms=False,
    ),
]
