"""Reset Grand Hotel Aurora to a realistic "working day" for hands-on testing.

Wipes Aurora's reservations, folios, tickets and night audits (users, rooms, documents and
chats are kept) and rebuilds a busy day relative to today: in-house guests, departures with
open balances and billing mistakes to fix, arrivals (one VIP in a dirty room, one into a room
that is still occupied until check-out), an overdue arrival from yesterday, and a closed day
two days ago for the night-audit history.

Usage (stack in Docker):
    docker compose exec -T backend python - < backend/app/scripts/demo_day.py
or locally:
    cd backend && .venv/bin/python -m app.scripts.demo_day
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select

from app.core.database import async_session_factory
from app.models.enums import (
    CardBrand,
    ChargeCategory,
    FolioEntryType,
    HousekeepingStatus,
    PaymentMethod,
    ReservationSource,
    ReservationStatus,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)
from app.models.pms import FolioTransaction, NightAudit, Reservation, Room, ServiceTicket
from app.models.property import Property
from app.models.user import User
from app.services.pms.mini_pms import MiniPMSAdapter

CITY_TAX = Decimal("7.00")

# (day offset from today, hh, mm) -> when a folio line was posted
When = tuple[int, int, int]
Charge = tuple[ChargeCategory, str, Decimal, When]
Payment = tuple[PaymentMethod, CardBrand | None, str, Decimal, When]


@dataclass(slots=True)
class Stay:
    guest: str
    email: str
    phone: str
    room: str
    check_in: int  # offset from today
    check_out: int
    source: ReservationSource
    partner: str | None
    rate_plan: str
    rate: str
    status: ReservationStatus
    notes: str | None = None
    adults: int = 2
    children: int = 0
    extras: list[Charge] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)


V, MC, AX, PB = CardBrand.VISA, CardBrand.MASTERCARD, CardBrand.AMEX, CardBrand.PAGOBANCOMAT
D = Decimal

STAYS: list[Stay] = [
    # ---- In casa, restano ----
    Stay(
        "Mario Rossi",
        "mario.rossi@example.it",
        "+39 347 1122334",
        "203",
        -1,
        2,
        ReservationSource.DIRECT,
        None,
        "BB_FLEX",
        "185.00",
        ReservationStatus.CHECKED_IN,
        "Preferenza camera silenziosa piano alto. Ha segnalato rumore condizionatore.",
        extras=[(ChargeCategory.MINIBAR, "Minibar acqua & snack", D("18.00"), (-1, 21, 40))],
        payments=[
            (PaymentMethod.CARD, V, "Acconto carta Visa **** 4821", D("200.00"), (-1, 15, 10))
        ],
    ),
    Stay(
        "Laura & Marco Bianchi",
        "bianchi.family@example.it",
        "+39 339 9988776",
        "201",
        -2,
        1,
        ReservationSource.TO,
        "Alpitour",
        "ALPITOUR-NET-2026",
        "118.00",
        ReservationStatus.CHECKED_IN,
        "Mezza pensione inclusa · Allotment Alpitour",
        extras=[(ChargeCategory.FNB, "Cena & vini extra ristorante", D("64.00"), (-1, 20, 30))],
        payments=[
            (
                PaymentMethod.AGENCY_VOUCHER,
                None,
                "Voucher Alpitour soggiorno 3 notti",
                D("354.00"),
                (-2, 14, 0),
            ),
            (PaymentMethod.CASH, None, "Extra ristorante in contanti", D("50.00"), (-1, 21, 5)),
        ],
    ),
    Stay(
        "James Miller",
        "j.miller@acmecorp.com",
        "+1 415 555 0199",
        "301",
        -1,
        3,
        ReservationSource.CORPORATE,
        "Acme Corp",
        "ACME_LRA_2026",
        "185.00",
        ReservationStatus.CHECKED_IN,
        "Fattura corporate 30gg intestata Acme Corp",
        adults=1,
        extras=[
            (ChargeCategory.SPA, "Ingresso Spa serale", D("45.00"), (-1, 19, 0)),
            (ChargeCategory.OTHER, "Lavanderia camicie", D("18.00"), (0, 7, 15)),
        ],
        payments=[
            (PaymentMethod.CARD, AX, "Preautorizzazione Amex **** 1004", D("400.00"), (-1, 11, 30))
        ],
    ),
    Stay(
        "Famiglia Russo",
        "russo.famiglia@example.it",
        "+39 335 7788990",
        "401",
        -3,
        3,
        ReservationSource.DIRECT,
        None,
        "SUITE_FAMILY",
        "480.00",
        ReservationStatus.CHECKED_IN,
        "2 bambini (6 e 9 anni) · L'ospite dice che il minibar del 18/12 gli è stato "
        "addebitato due volte",
        children=2,
        extras=[
            (ChargeCategory.FNB, "Room service cena", D("38.00"), (-2, 20, 10)),
            (ChargeCategory.MINIBAR, "Minibar", D("26.00"), (-1, 9, 0)),
            (ChargeCategory.MINIBAR, "Minibar", D("26.00"), (-1, 9, 2)),
            (ChargeCategory.BREAKFAST, "Colazione in camera", D("32.00"), (0, 6, 45)),
        ],
        payments=[
            (PaymentMethod.CARD, MC, "Acconto Mastercard **** 5502", D("1000.00"), (-3, 16, 0))
        ],
    ),
    # ---- Partenze di oggi ----
    Stay(
        "Elena Greco",
        "elena.greco@example.it",
        "+39 348 7766554",
        "101",
        -2,
        0,
        ReservationSource.OTA,
        "Expedia",
        "NON_REFUNDABLE",
        "180.00",
        ReservationStatus.CHECKED_IN,
        "Partenza ore 10:30 · Conto già saldato",
        extras=[(ChargeCategory.BREAKFAST, "Room service colazione", D("24.00"), (-1, 7, 30))],
        payments=[
            (PaymentMethod.CARD, PB, "Saldo PagoBANCOMAT POS 01", D("384.00"), (-1, 18, 0)),
            (PaymentMethod.CASH, None, "Tassa soggiorno contanti", D("28.00"), (-1, 18, 2)),
        ],
    ),
    Stay(
        "Luca Esposito",
        "l.esposito@example.it",
        "+39 333 1234567",
        "104",
        -3,
        0,
        ReservationSource.DIRECT,
        None,
        "BB_FLEX",
        "230.00",
        ReservationStatus.CHECKED_IN,
        "Cliente abituale · Late check-out ore 13:00 omaggio",
        adults=1,
        extras=[(ChargeCategory.FNB, "Bar aperitivo", D("32.00"), (-1, 19, 45))],
        payments=[
            (
                PaymentMethod.BANK_TRANSFER,
                None,
                "Bonifico anticipato camera",
                D("690.00"),
                (-5, 10, 0),
            )
        ],
    ),
    Stay(
        "Thomas Becker",
        "t.becker@example.de",
        "+49 160 2233445",
        "204",
        -1,
        0,
        ReservationSource.OTA,
        "Booking.com",
        "BAR_BB",
        "240.00",
        ReservationStatus.CHECKED_IN,
        "Paga con carta alla partenza · Dice che il parcheggio gli è stato addebitato due volte",
        extras=[
            (ChargeCategory.OTHER, "Parcheggio garage", D("20.00"), (-1, 16, 0)),
            (ChargeCategory.OTHER, "Parcheggio garage", D("20.00"), (-1, 16, 1)),
        ],
    ),
    Stay(
        "Anna Galli",
        "anna.galli@example.it",
        "+39 328 5566778",
        "305",
        -2,
        0,
        ReservationSource.DIRECT,
        None,
        "BB_FLEX",
        "185.00",
        ReservationStatus.CHECKED_IN,
        "Lamentela: aria condizionata rumorosa tutta la notte. La direzione ha promesso uno "
        "sconto del 20% sulla camera.",
        payments=[(PaymentMethod.CARD, V, "Acconto Visa **** 3377", D("185.00"), (-2, 15, 30))],
    ),
    # ---- Arrivi di oggi ----
    Stay(
        "Giulia Ferrari",
        "giulia.ferrari@example.it",
        "+39 340 8899001",
        "102",
        0,
        3,
        ReservationSource.DIRECT,
        None,
        "BB_FLEX",
        "180.00",
        ReservationStatus.CONFIRMED,
        "Arrivo previsto ore 15:00",
        payments=[
            (PaymentMethod.CASH, None, "Caparra contanti al banco", D("150.00"), (-10, 11, 0))
        ],
    ),
    Stay(
        "Hans Weber",
        "h.weber@example.de",
        "+49 171 445599",
        "202",
        0,
        2,
        ReservationSource.OTA,
        "Booking.com",
        "RO_FLEX",
        "185.00",
        ReservationStatus.CONFIRMED,
        "Richiesta camera tranquilla lato cortile",
    ),
    Stay(
        "Sofia Conti",
        "sofia.conti@example.it",
        "+39 349 6655443",
        "307",
        0,
        4,
        ReservationSource.MICE,
        "Congresso Moda Milano",
        "MICE_DELUXE",
        "310.00",
        ReservationStatus.CONFIRMED,
        "VIP relatrice congresso · Arrivo ore 14:00 · Bottiglia prosecco in camera",
        payments=[
            (PaymentMethod.CARD, V, "Deposito 1a notte Visa **** 9901", D("310.00"), (-7, 12, 0))
        ],
    ),
    Stay(
        "Kenji Tanaka",
        "k.tanaka@example.jp",
        "+81 90 1234 5678",
        "104",
        0,
        2,
        ReservationSource.OTA,
        "Expedia",
        "BAR_RO",
        "230.00",
        ReservationStatus.CONFIRMED,
        "Arrivo ore 12:00 · La camera è ancora occupata da Esposito (late check-out 13:00)",
        adults=1,
    ),
    Stay(
        "Riccardo Moretti",
        "r.moretti@example.it",
        "+39 331 9900112",
        "306",
        0,
        1,
        ReservationSource.DIRECT,
        None,
        "BB_FLEX",
        "185.00",
        ReservationStatus.CONFIRMED,
        "Arrivo tardi, verso le 22:30",
        adults=1,
    ),
    # ---- Arrivo di ieri mai presentato ----
    Stay(
        "Paolo Marchetti",
        "p.marchetti@example.it",
        "+39 338 4455221",
        "103",
        -1,
        1,
        ReservationSource.OTA,
        "Booking.com",
        "BAR_RO",
        "230.00",
        ReservationStatus.CONFIRMED,
        "Non si è presentato ieri sera, telefono spento",
    ),
    # ---- Prossimi giorni ----
    Stay(
        "Famiglia Colombo",
        "colombo@example.it",
        "+39 347 6677889",
        "305",
        1,
        4,
        ReservationSource.DIRECT,
        None,
        "BB_FLEX",
        "185.00",
        ReservationStatus.CONFIRMED,
        "Culla in camera",
        children=1,
    ),
    Stay(
        "Claire Moreau",
        "c.moreau@example.fr",
        "+33 6 12 34 56 78",
        "204",
        2,
        6,
        ReservationSource.OTA,
        "Booking.com",
        "BB_FLEX",
        "245.00",
        ReservationStatus.CONFIRMED,
        "Anniversario",
    ),
    Stay(
        "Marta Ricci",
        "marta.ricci@example.it",
        "+39 333 2211009",
        "202",
        2,
        5,
        ReservationSource.DIRECT,
        None,
        "BB_FLEX",
        "185.00",
        ReservationStatus.CONFIRMED,
    ),
    Stay(
        "Gruppo Touring Nord",
        "booking@touringnord.it",
        "+39 02 998811",
        "102",
        3,
        7,
        ReservationSource.TO,
        "Alpitour",
        "ALPITOUR-NET-2026",
        "118.00",
        ReservationStatus.CONFIRMED,
        "Allotment gruppo",
    ),
]

HOUSEKEEPING: dict[str, HousekeepingStatus] = {
    "103": HousekeepingStatus.INSPECTING,
    "306": HousekeepingStatus.DIRTY,
    "307": HousekeepingStatus.DIRTY,
    "402": HousekeepingStatus.OUT_OF_ORDER,
}

TICKETS: list[tuple[str, TicketDepartment, TicketPriority, TicketStatus, str]] = [
    (
        "203",
        TicketDepartment.MAINTENANCE,
        TicketPriority.HIGH,
        TicketStatus.OPEN,
        "Rumore anomalo split aria condizionata",
    ),
    (
        "305",
        TicketDepartment.MAINTENANCE,
        TicketPriority.NORMAL,
        TicketStatus.OPEN,
        "Aria condizionata rumorosa, controllare prima del prossimo arrivo",
    ),
    (
        "307",
        TicketDepartment.HOUSEKEEPING,
        TicketPriority.HIGH,
        TicketStatus.IN_PROGRESS,
        "Preparare camera VIP congresso: prosecco e kit cortesia",
    ),
    (
        "306",
        TicketDepartment.HOUSEKEEPING,
        TicketPriority.NORMAL,
        TicketStatus.OPEN,
        "Pulizia completa e cambio biancheria prima dell'arrivo serale",
    ),
    (
        "402",
        TicketDepartment.MAINTENANCE,
        TicketPriority.URGENT,
        TicketStatus.IN_PROGRESS,
        "Perdita d'acqua dal box doccia, camera fuori servizio",
    ),
    (
        "401",
        TicketDepartment.MAINTENANCE,
        TicketPriority.LOW,
        TicketStatus.OPEN,
        "Lampadina comodino da sostituire",
    ),
]


async def reset_demo_day() -> None:
    today = date.today()
    now = datetime.now(UTC)

    def at(when: When) -> datetime:
        offset, hh, mm = when
        moment = datetime.combine(today + timedelta(days=offset), time(hh, mm), tzinfo=UTC)
        return min(moment, now - timedelta(minutes=1))

    async with async_session_factory() as db:
        aurora = (await db.execute(select(Property).where(Property.code == "AURORA"))).scalar_one()
        desk = (await db.execute(select(User).where(User.email == "desk@aurora.it"))).scalar_one()
        manager = (
            await db.execute(select(User).where(User.email == "manager@aurora.it"))
        ).scalar_one()
        rooms = {
            r.number: r
            for r in (await db.execute(select(Room).where(Room.property_id == aurora.id)))
            .scalars()
            .all()
        }

        for model in (NightAudit, ServiceTicket, Reservation):
            await db.execute(delete(model).where(model.property_id == aurora.id))

        for number, room in rooms.items():
            room.housekeeping_status = HOUSEKEEPING.get(number, HousekeepingStatus.CLEAN).value

        for stay in STAYS:
            ci, co = today + timedelta(days=stay.check_in), today + timedelta(days=stay.check_out)
            rate = Decimal(stay.rate)
            res = Reservation(
                property_id=aurora.id,
                guest_name=stay.guest,
                guest_email=stay.email,
                guest_phone=stay.phone,
                adults=stay.adults,
                children=stay.children,
                room_id=rooms[stay.room].id,
                check_in=ci,
                check_out=co,
                source=stay.source.value,
                partner_name=stay.partner,
                rate_plan=stay.rate_plan,
                nightly_rate=rate,
                city_tax_per_night=CITY_TAX,
                notes=stay.notes,
                status=stay.status.value,
                created_at=at((min(stay.check_in, 0) - 14, 10, 0)),
            )
            db.add(res)
            await db.flush()

            # Room and city tax are posted when the guest checks in.
            if stay.status == ReservationStatus.CHECKED_IN:
                nights = (co - ci).days
                checkin_at = (stay.check_in, 14, 30)
                db.add_all(
                    [
                        _charge(
                            res.id,
                            aurora.id,
                            desk.id,
                            ChargeCategory.ROOM,
                            f"Soggiorno {nights} notti ({stay.rate_plan} · €{rate}/n)",
                            rate * nights,
                            at(checkin_at),
                        ),
                        _charge(
                            res.id,
                            aurora.id,
                            desk.id,
                            ChargeCategory.CITY_TAX,
                            f"Tassa di soggiorno ({stay.adults} adulti × {nights} notti)",
                            CITY_TAX * nights * stay.adults,
                            at(checkin_at),
                        ),
                    ]
                )
            for category, desc, amount, when in stay.extras:
                db.add(_charge(res.id, aurora.id, desk.id, category, desc, amount, at(when)))
            for method, brand, desc, amount, when in stay.payments:
                db.add(
                    FolioTransaction(
                        property_id=aurora.id,
                        reservation_id=res.id,
                        entry_type=FolioEntryType.PAYMENT.value,
                        payment_method=method.value,
                        card_brand=brand.value if brand else None,
                        description=desc,
                        amount=amount,
                        posted_by=desk.id,
                        posted_at=at(when),
                    )
                )

        for number, dept, prio, status, summary in TICKETS:
            db.add(
                ServiceTicket(
                    property_id=aurora.id,
                    room_id=rooms[number].id,
                    department=dept.value,
                    priority=prio.value,
                    summary=summary,
                    status=status.value,
                    created_by=desk.id,
                    created_at=at((-1, 9, 0)),
                )
            )
        await db.commit()

        # Day before yesterday was closed regularly by the manager (history for the report).
        await MiniPMSAdapter(db).close_business_day(
            aurora.id,
            today - timedelta(days=2),
            actor_user_id=manager.id,
            mark_no_shows=False,
            notes="Chiusura regolare, cassa quadrata.",
        )

    print(f"Giornata di prova pronta per il {today:%d/%m/%Y} (Grand Hotel Aurora).")


def _charge(
    reservation_id: UUID,
    property_id: UUID,
    user_id: UUID,
    category: ChargeCategory,
    description: str,
    amount: Decimal,
    posted_at: datetime,
) -> FolioTransaction:
    return FolioTransaction(
        property_id=property_id,
        reservation_id=reservation_id,
        entry_type=FolioEntryType.CHARGE.value,
        charge_category=category.value,
        description=description,
        amount=amount,
        posted_by=user_id,
        posted_at=posted_at,
    )


if __name__ == "__main__":
    asyncio.run(reset_demo_day())
