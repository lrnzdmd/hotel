"""Idempotent demo seeder for Grand Hotel Aurora + Boutique Villa Sole.

Usage:
    python -m app.scripts.seed_demo
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import textwrap
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import async_session_factory
from app.core.security import hash_password
from app.models.document import Document
from app.models.enums import (
    CardBrand,
    ChargeCategory,
    DocumentCategory,
    DocumentStatus,
    FolioEntryType,
    HousekeepingStatus,
    PaymentMethod,
    ReservationSource,
    ReservationStatus,
    Role,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)
from app.models.pms import FolioTransaction, Reservation, Room, ServiceTicket
from app.models.property import Membership, Property
from app.models.user import User
from app.services.embeddings import (
    DeterministicHashEmbeddingClient,
    EmbeddingClient,
    LlamaServerEmbeddingClient,
)
from app.services.indexing import index_document
from app.services.storage import LocalFileStorage

logger = logging.getLogger(__name__)

DEMO_PASSWORD = "HotelDemo2026!"  # noqa: S105


@dataclass(frozen=True, slots=True)
class DemoDocSpec:
    property_id: UUID
    uploaded_by: UUID
    title: str
    filename: str
    category: DocumentCategory
    min_role: Role
    department: str
    pages: list[tuple[str, list[str]]]
    partner_name: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None


def build_multipage_pdf(pages: list[tuple[str, list[str]]]) -> bytes:
    """Generate a clean, valid, multi-page PDF with Helvetica text (zero external deps)."""
    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"",  # Placeholder for Pages tree (obj 2)
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
    ]
    page_ids: list[int] = []
    next_obj = 5

    def _pdf_escape(s: str) -> str:
        ascii_safe = s.encode("latin-1", errors="replace").decode("latin-1")
        return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    for title, paragraphs in pages:
        lines: list[bytes] = [
            b"BT",
            b"/F2 15 Tf",
            b"56 750 Td",
            f"({_pdf_escape(title)}) Tj".encode("latin-1"),
            b"/F1 11 Tf",
            b"0 -26 Td",
        ]
        for para in paragraphs:
            wrapped = textwrap.wrap(para, width=82) or [""]
            for line in wrapped:
                lines.append(f"({_pdf_escape(line)}) Tj".encode("latin-1"))
                lines.append(b"0 -16 Td")
            lines.append(b"0 -10 Td")
        lines.append(b"ET\n")
        stream = b"\n".join(lines)

        content_id = next_obj
        page_id = next_obj + 1
        next_obj += 2

        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        )
        objects.append(
            (
                f"{page_id} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {content_id} 0 R >>\nendobj\n"
            ).encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[1] = (
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>\nendobj\n"
    ).encode("ascii")

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)

    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buf.write(f"{offset:010d} 00000 n \n".encode("ascii"))

    buf.write(
        (f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n").encode(
            "ascii"
        )
    )
    return buf.getvalue()


async def _get_or_create_property(
    db: AsyncSession,
    *,
    code: str,
    name: str,
    star_rating: int,
) -> Property:
    existing = (
        await db.execute(select(Property).where(Property.code == code))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    # Demo rate: each real hotel sets its own Comune's rate in the settings.
    prop = Property(
        name=name, code=code, star_rating=star_rating, city_tax_per_night=Decimal("7.00")
    )
    db.add(prop)
    await db.flush()
    return prop


async def _get_or_create_user(
    db: AsyncSession,
    *,
    email: str,
    full_name: str,
    password: str,
) -> User:
    existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        return existing
    user = User(
        email=email,
        full_name=full_name,
        password_hash=hash_password(password),
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _ensure_membership(
    db: AsyncSession,
    *,
    user_id: UUID,
    property_id: UUID,
    role: Role,
    department: str,
) -> None:
    existing = (
        await db.execute(
            select(Membership).where(
                Membership.user_id == user_id,
                Membership.property_id == property_id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            Membership(
                user_id=user_id,
                property_id=property_id,
                role=role.value,
                department=department,
            )
        )
        await db.flush()


async def _ensure_room(
    db: AsyncSession,
    *,
    property_id: UUID,
    number: str,
    floor: int,
    category: RoomCategory,
    hk_status: HousekeepingStatus,
    base_rate: Decimal,
) -> Room:
    existing = (
        await db.execute(select(Room).where(Room.property_id == property_id, Room.number == number))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    room = Room(
        property_id=property_id,
        number=number,
        floor=floor,
        category=category.value,
        housekeeping_status=hk_status.value,
        base_rate=base_rate,
    )
    db.add(room)
    await db.flush()
    return room


async def _ensure_pdf_document(
    db: AsyncSession,
    *,
    spec: DemoDocSpec,
    storage: LocalFileStorage,
    embedder: EmbeddingClient,
) -> Document:
    existing = (
        await db.execute(
            select(Document).where(
                Document.property_id == spec.property_id,
                Document.filename == spec.filename,
                Document.archived_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status == DocumentStatus.READY.value:
        return existing

    pdf_bytes = build_multipage_pdf(spec.pages)
    rel_path = Path(str(spec.property_id)) / f"{uuid4()}.pdf"
    abs_path = storage.resolve_path(str(rel_path))
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(pdf_bytes)

    doc = Document(
        property_id=spec.property_id,
        title=spec.title,
        filename=spec.filename,
        content_type="application/pdf",
        sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        storage_path=str(rel_path),
        category=spec.category.value,
        min_role=spec.min_role.value,
        department=spec.department,
        partner_name=spec.partner_name,
        valid_from=spec.valid_from,
        valid_to=spec.valid_to,
        status=DocumentStatus.PENDING.value,
        uploaded_by=spec.uploaded_by,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    return await index_document(db, document_id=doc.id, embedder=embedder, storage=storage)


async def seed_demo_data(
    db: AsyncSession,
    *,
    storage: LocalFileStorage,
    embedder: EmbeddingClient,
) -> dict[str, int]:
    """Populate realistic demo hotels, staff, 20 rooms, reservations, tickets, and PDFs."""
    today = date.today()

    aurora = await _get_or_create_property(
        db, code="AURORA", name="Grand Hotel Aurora", star_rating=5
    )
    sole = await _get_or_create_property(db, code="SOLE", name="Boutique Villa Sole", star_rating=4)

    desk_user = await _get_or_create_user(
        db, email="desk@aurora.it", full_name="Giulia Rossi", password=DEMO_PASSWORD
    )
    bo_user = await _get_or_create_user(
        db, email="backoffice@aurora.it", full_name="Paolo Riva", password=DEMO_PASSWORD
    )
    mgr_aurora = await _get_or_create_user(
        db, email="manager@aurora.it", full_name="Elena Conti", password=DEMO_PASSWORD
    )
    mgr_sole = await _get_or_create_user(
        db, email="director@sole.it", full_name="Sofia Neri", password=DEMO_PASSWORD
    )

    await _ensure_membership(
        db,
        user_id=desk_user.id,
        property_id=aurora.id,
        role=Role.FRONT_DESK,
        department="front_desk",
    )
    await _ensure_membership(
        db,
        user_id=bo_user.id,
        property_id=aurora.id,
        role=Role.BACK_OFFICE,
        department="booking",
    )
    await _ensure_membership(
        db,
        user_id=bo_user.id,
        property_id=sole.id,
        role=Role.BACK_OFFICE,
        department="booking",
    )
    await _ensure_membership(
        db,
        user_id=mgr_aurora.id,
        property_id=aurora.id,
        role=Role.MANAGER,
        department="management",
    )
    await _ensure_membership(
        db,
        user_id=mgr_sole.id,
        property_id=sole.id,
        role=Role.MANAGER,
        department="management",
    )

    # 14 rooms on Grand Hotel Aurora + 6 rooms on Boutique Villa Sole = 20 rooms total
    aurora_specs: list[tuple[str, int, RoomCategory, HousekeepingStatus, str]] = [
        ("101", 1, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "180.00"),
        ("102", 1, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "180.00"),
        ("103", 1, RoomCategory.SUPERIOR, HousekeepingStatus.INSPECTING, "230.00"),
        ("104", 1, RoomCategory.SUPERIOR, HousekeepingStatus.CLEAN, "230.00"),
        ("201", 2, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "185.00"),
        ("202", 2, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "185.00"),
        ("203", 2, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "185.00"),
        ("204", 2, RoomCategory.SUPERIOR, HousekeepingStatus.CLEAN, "240.00"),
        ("301", 3, RoomCategory.SUPERIOR, HousekeepingStatus.CLEAN, "245.00"),
        ("305", 3, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "185.00"),
        ("306", 3, RoomCategory.STANDARD, HousekeepingStatus.DIRTY, "185.00"),
        ("307", 3, RoomCategory.DELUXE, HousekeepingStatus.CLEAN, "310.00"),
        ("401", 4, RoomCategory.SUITE, HousekeepingStatus.CLEAN, "480.00"),
        ("402", 4, RoomCategory.DELUXE, HousekeepingStatus.OUT_OF_ORDER, "310.00"),
    ]
    aurora_rooms: dict[str, Room] = {}
    for num, fl, cat, hk, rate in aurora_specs:
        aurora_rooms[num] = await _ensure_room(
            db,
            property_id=aurora.id,
            number=num,
            floor=fl,
            category=cat,
            hk_status=hk,
            base_rate=Decimal(rate),
        )

    sole_specs: list[tuple[str, int, RoomCategory, HousekeepingStatus, str]] = [
        ("101", 1, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "145.00"),
        ("102", 1, RoomCategory.STANDARD, HousekeepingStatus.DIRTY, "145.00"),
        ("103", 1, RoomCategory.SUPERIOR, HousekeepingStatus.CLEAN, "195.00"),
        ("201", 2, RoomCategory.SUPERIOR, HousekeepingStatus.CLEAN, "205.00"),
        ("202", 2, RoomCategory.DELUXE, HousekeepingStatus.CLEAN, "260.00"),
        ("203", 2, RoomCategory.SUITE, HousekeepingStatus.CLEAN, "380.00"),
    ]
    sole_rooms: dict[str, Room] = {}
    for num, fl, cat, hk, rate in sole_specs:
        sole_rooms[num] = await _ensure_room(
            db,
            property_id=sole.id,
            number=num,
            floor=fl,
            category=cat,
            hk_status=hk,
            base_rate=Decimal(rate),
        )

    # Seed realistic reservations & folio transactions on Aurora & Villa Sole (idempotent)
    @dataclass(frozen=True, slots=True)
    class _DemoResSpec:
        property_id: UUID
        guest_name: str
        guest_email: str
        guest_phone: str
        adults: int
        room_id: UUID
        check_in: date
        check_out: date
        source: ReservationSource
        partner_name: str | None
        rate_plan: str
        nightly_rate: Decimal
        notes: str | None
        status: ReservationStatus
        extra_charges: list[tuple[ChargeCategory, str, Decimal]]
        payments: list[tuple[PaymentMethod, CardBrand | None, str, Decimal]]

    demo_reservations: list[_DemoResSpec] = [
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Mario Rossi",
            guest_email="mario.rossi@example.it",
            guest_phone="+39 347 1122334",
            adults=2,
            room_id=aurora_rooms["203"].id,
            check_in=today - timedelta(days=1),
            check_out=today + timedelta(days=2),
            source=ReservationSource.DIRECT,
            partner_name=None,
            rate_plan="BB_FLEX",
            nightly_rate=Decimal("185.00"),
            notes="Preferenza camera silenziosa piano alto. Ha segnalato rumore condizionatore.",
            status=ReservationStatus.CHECKED_IN,
            extra_charges=[(ChargeCategory.MINIBAR, "Minibar acqua & snack", Decimal("18.00"))],
            payments=[
                (
                    PaymentMethod.CARD,
                    CardBrand.VISA,
                    "Acconto carta Visa **** 4821",
                    Decimal("200.00"),
                )
            ],
        ),
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Laura & Marco Bianchi",
            guest_email="bianchi.family@example.it",
            guest_phone="+39 339 9988776",
            adults=2,
            room_id=aurora_rooms["201"].id,
            check_in=today - timedelta(days=2),
            check_out=today + timedelta(days=1),
            source=ReservationSource.TO,
            partner_name="Alpitour",
            rate_plan="ALPITOUR-NET-2026",
            nightly_rate=Decimal("118.00"),
            notes="Mezza pensione inclusa · Allotment Alpitour",
            status=ReservationStatus.CHECKED_IN,
            extra_charges=[(ChargeCategory.FNB, "Cena & vini extra ristorante", Decimal("64.00"))],
            payments=[
                (
                    PaymentMethod.AGENCY_VOUCHER,
                    None,
                    "Voucher Alpitour soggiorno 3 notti",
                    Decimal("354.00"),
                ),
                (PaymentMethod.CASH, None, "Saldo extra + tassa in contanti", Decimal("50.00")),
            ],
        ),
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="James Miller",
            guest_email="j.miller@acmecorp.com",
            guest_phone="+1 415 555 0199",
            adults=1,
            room_id=aurora_rooms["301"].id,
            check_in=today - timedelta(days=1),
            check_out=today + timedelta(days=3),
            source=ReservationSource.CORPORATE,
            partner_name="Acme Corp",
            rate_plan="ACME_LRA_2026",
            nightly_rate=Decimal("185.00"),
            notes="Early check-in richiesto · Fattura corporate 30gg",
            status=ReservationStatus.CHECKED_IN,
            extra_charges=[(ChargeCategory.SPA, "Ingresso Spa serale", Decimal("45.00"))],
            payments=[
                (
                    PaymentMethod.CARD,
                    CardBrand.AMEX,
                    "Preautorizzazione / incasso Amex **** 1004",
                    Decimal("400.00"),
                )
            ],
        ),
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Marco De Luca",
            guest_email="m.deluca@example.it",
            guest_phone="+39 320 4455667",
            adults=2,
            room_id=aurora_rooms["204"].id,
            check_in=today - timedelta(days=1),
            check_out=today + timedelta(days=1),
            source=ReservationSource.OTA,
            partner_name="Booking.com",
            rate_plan="BAR_BB",
            nightly_rate=Decimal("240.00"),
            notes="Culla non necessaria, cuscini anallergici",
            status=ReservationStatus.CHECKED_IN,
            extra_charges=[],
            payments=[
                (
                    PaymentMethod.CARD,
                    CardBrand.MASTERCARD,
                    "Carta Mastercard **** 7712",
                    Decimal("240.00"),
                )
            ],
        ),
        # Departures today
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Elena Greco",
            guest_email="elena.greco@example.it",
            guest_phone="+39 348 7766554",
            adults=2,
            room_id=aurora_rooms["101"].id,
            check_in=today - timedelta(days=2),
            check_out=today,
            source=ReservationSource.OTA,
            partner_name="Expedia",
            rate_plan="NON_REFUNDABLE",
            nightly_rate=Decimal("180.00"),
            notes="Partenza ore 10:30 · Richiesta fattura",
            status=ReservationStatus.CHECKED_IN,
            extra_charges=[(ChargeCategory.BREAKFAST, "Room service colazione", Decimal("24.00"))],
            payments=[
                (
                    PaymentMethod.CARD,
                    CardBrand.PAGOBANCOMAT,
                    "Saldo PagoBANCOMAT POS 01",
                    Decimal("384.00"),
                ),
                (PaymentMethod.CASH, None, "Tassa soggiorno contanti", Decimal("28.00")),
            ],
        ),
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Luca Esposito",
            guest_email="l.esposito@example.it",
            guest_phone="+39 333 1234567",
            adults=1,
            room_id=aurora_rooms["104"].id,
            check_in=today - timedelta(days=3),
            check_out=today,
            source=ReservationSource.DIRECT,
            partner_name=None,
            rate_plan="BB_FLEX",
            nightly_rate=Decimal("230.00"),
            notes="Cliente abituale · Late check-out ore 13:00 omaggio",
            status=ReservationStatus.CHECKED_IN,
            extra_charges=[(ChargeCategory.FNB, "Bar aperitivo", Decimal("32.00"))],
            payments=[
                (PaymentMethod.BANK_TRANSFER, None, "Bonifico anticipato saldo", Decimal("722.00"))
            ],
        ),
        # Arrivals today
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Giulia Ferrari",
            guest_email="giulia.ferrari@example.it",
            guest_phone="+39 340 8899001",
            adults=2,
            room_id=aurora_rooms["102"].id,
            check_in=today,
            check_out=today + timedelta(days=3),
            source=ReservationSource.DIRECT,
            partner_name=None,
            rate_plan="BB_FLEX",
            nightly_rate=Decimal("180.00"),
            notes="Arrivo previsto ore 15:00",
            status=ReservationStatus.CONFIRMED,
            extra_charges=[],
            payments=[(PaymentMethod.CASH, None, "Caparra contanti al banco", Decimal("150.00"))],
        ),
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Hans Weber",
            guest_email="h.weber@example.de",
            guest_phone="+49 171 445599",
            adults=2,
            room_id=aurora_rooms["202"].id,
            check_in=today,
            check_out=today + timedelta(days=2),
            source=ReservationSource.OTA,
            partner_name="Booking.com",
            rate_plan="RO_FLEX",
            nightly_rate=Decimal("185.00"),
            notes="Richiesta camera tranquilla lato cortile",
            status=ReservationStatus.CONFIRMED,
            extra_charges=[],
            payments=[],
        ),
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Sofia Conti",
            guest_email="sofia.conti@example.it",
            guest_phone="+39 349 6655443",
            adults=2,
            room_id=aurora_rooms["307"].id,
            check_in=today,
            check_out=today + timedelta(days=4),
            source=ReservationSource.MICE,
            partner_name="Congresso Moda Milano",
            rate_plan="MICE_DELUXE",
            nightly_rate=Decimal("310.00"),
            notes="VIP relatrice congresso · Bottiglia prosecco in camera",
            status=ReservationStatus.CONFIRMED,
            extra_charges=[],
            payments=[
                (
                    PaymentMethod.CARD,
                    CardBrand.VISA,
                    "Deposito 1a notte Visa **** 9901",
                    Decimal("310.00"),
                )
            ],
        ),
        # Upcoming reservations (Tape Chart coverage across next 10 days, keeping 305 & 401 free!)
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Claire Moreau",
            guest_email="c.moreau@example.fr",
            guest_phone="+33 6 12 34 56 78",
            adults=2,
            room_id=aurora_rooms["204"].id,
            check_in=today + timedelta(days=2),
            check_out=today + timedelta(days=6),
            source=ReservationSource.OTA,
            partner_name="Booking.com",
            rate_plan="BB_FLEX",
            nightly_rate=Decimal("245.00"),
            notes="Anniversario",
            status=ReservationStatus.CONFIRMED,
            extra_charges=[],
            payments=[],
        ),
        _DemoResSpec(
            property_id=aurora.id,
            guest_name="Gruppo Touring Nord",
            guest_email="booking@touringnord.it",
            guest_phone="+39 02 998811",
            adults=2,
            room_id=aurora_rooms["102"].id,
            check_in=today + timedelta(days=4),
            check_out=today + timedelta(days=8),
            source=ReservationSource.TO,
            partner_name="Alpitour",
            rate_plan="ALPITOUR-NET-2026",
            nightly_rate=Decimal("118.00"),
            notes="Allotment gruppo",
            status=ReservationStatus.CONFIRMED,
            extra_charges=[],
            payments=[],
        ),
        _DemoResSpec(
            property_id=sole.id,
            guest_name="Chiara Lombardi",
            guest_email="chiara.lombardi@example.it",
            guest_phone="+39 345 1122000",
            adults=2,
            room_id=sole_rooms["201"].id,
            check_in=today,
            check_out=today + timedelta(days=2),
            source=ReservationSource.OTA,
            partner_name="Booking.com",
            rate_plan="BAR_RO",
            nightly_rate=Decimal("205.00"),
            notes="Vista lago",
            status=ReservationStatus.CHECKED_IN,
            extra_charges=[],
            payments=[
                (
                    PaymentMethod.CARD,
                    CardBrand.MASTERCARD,
                    "Acconto Mastercard **** 3310",
                    Decimal("205.00"),
                )
            ],
        ),
    ]

    for spec in demo_reservations:
        exists = (
            await db.execute(
                select(Reservation).where(
                    Reservation.property_id == spec.property_id,
                    Reservation.guest_name == spec.guest_name,
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            continue

        res = Reservation(
            property_id=spec.property_id,
            guest_name=spec.guest_name,
            guest_email=spec.guest_email,
            guest_phone=spec.guest_phone,
            adults=spec.adults,
            children=0,
            room_id=spec.room_id,
            check_in=spec.check_in,
            check_out=spec.check_out,
            source=spec.source.value,
            partner_name=spec.partner_name,
            rate_plan=spec.rate_plan,
            nightly_rate=spec.nightly_rate,
            city_tax_per_night=Decimal("7.00"),
            notes=spec.notes,
            status=spec.status.value,
        )
        db.add(res)
        await db.flush()

        nights = max(1, (spec.check_out - spec.check_in).days)
        db.add(
            FolioTransaction(
                property_id=spec.property_id,
                reservation_id=res.id,
                entry_type=FolioEntryType.CHARGE.value,
                charge_category=ChargeCategory.ROOM.value,
                description=f"Soggiorno {nights} notti ({spec.rate_plan} · €{spec.nightly_rate}/n)",
                amount=spec.nightly_rate * nights,
                posted_by=desk_user.id,
            )
        )
        db.add(
            FolioTransaction(
                property_id=spec.property_id,
                reservation_id=res.id,
                entry_type=FolioEntryType.CHARGE.value,
                charge_category=ChargeCategory.CITY_TAX.value,
                description=f"Tassa di soggiorno ({spec.adults} adulti × {nights} notti)",
                amount=Decimal("7.00") * nights * spec.adults,
                posted_by=desk_user.id,
            )
        )
        for charge_cat, desc, amt in spec.extra_charges:
            db.add(
                FolioTransaction(
                    property_id=spec.property_id,
                    reservation_id=res.id,
                    entry_type=FolioEntryType.CHARGE.value,
                    charge_category=charge_cat.value,
                    description=desc,
                    amount=amt,
                    posted_by=desk_user.id,
                )
            )
        for pm, brand, desc, amt in spec.payments:
            db.add(
                FolioTransaction(
                    property_id=spec.property_id,
                    reservation_id=res.id,
                    entry_type=FolioEntryType.PAYMENT.value,
                    payment_method=pm.value,
                    card_brand=brand.value if brand else None,
                    description=desc,
                    amount=amt,
                    posted_by=desk_user.id,
                )
            )

    # Seed initial service tickets on Aurora
    existing_tickets = (
        (await db.execute(select(ServiceTicket).where(ServiceTicket.property_id == aurora.id)))
        .scalars()
        .all()
    )
    if not existing_tickets:
        db.add_all(
            [
                ServiceTicket(
                    property_id=aurora.id,
                    room_id=aurora_rooms["203"].id,
                    department=TicketDepartment.MAINTENANCE.value,
                    priority=TicketPriority.HIGH.value,
                    summary="Verifica rumore anomalo split aria condizionata in camera 203",
                    status=TicketStatus.OPEN.value,
                    created_by=desk_user.id,
                ),
                ServiceTicket(
                    property_id=aurora.id,
                    room_id=aurora_rooms["306"].id,
                    department=TicketDepartment.HOUSEKEEPING.value,
                    priority=TicketPriority.NORMAL.value,
                    summary="Riassetto completo partenza camera 306",
                    status=TicketStatus.OPEN.value,
                    created_by=desk_user.id,
                ),
            ]
        )

    await db.commit()

    demo_docs: list[DemoDocSpec] = [
        DemoDocSpec(
            property_id=aurora.id,
            uploaded_by=mgr_aurora.id,
            title="SOP Front Desk — Grand Hotel Aurora",
            filename="SOP_FrontDesk_Aurora.pdf",
            category=DocumentCategory.SOP,
            min_role=Role.FRONT_DESK,
            department="front_desk",
            pages=[
                (
                    "SOP Front Desk - Pagina 1: Check-in e Tassa di Soggiorno",
                    [
                        "1. Registrazione ospiti: richiedere documento di identita valido per "
                        "ogni ospite e trasmettere la schedina su Alloggiati Web entro 24 ore.",
                        "2. Tassa di Soggiorno (Milano 5 stelle): 7,00 EUR a persona a notte. "
                        "Esenzioni: minori sotto i 14 anni (codice PMS: TAX-EX-14), residenti "
                        "nel Comune e autisti/accompagnatori gruppi autorizzati.",
                    ],
                ),
                (
                    "SOP Front Desk - Pagina 2: Procedura Cambio Camera (Room Move)",
                    [
                        "In caso di segnalazione guasto o rumore da parte di un ospite in house:",
                        "1. Verificare nel PMS la categoria prenotata e cercare una camera "
                        "libera e PULITA (clean) della stessa categoria.",
                        "2. Lo spostamento in stessa categoria puo essere confermato "
                        "direttamente dal Front Desk con 1 click; il sistema marca la camera "
                        "precedente come 'dirty' e apre automaticamente il ticket Housekeeping.",
                        "3. Eventuali upgrade gratuiti a categoria superiore (es. da Standard "
                        "a Deluxe o Suite) richiedono SEMPRE approvazione della Direzione.",
                    ],
                ),
                (
                    "SOP Front Desk - Pagina 3: Late Check-out ed Emergenze",
                    [
                        "Late check-out fino alle 13:00 gratuito per ospiti diretti o Corporate "
                        "previa verifica occupazione. Oltre le 13:00 supplemento 50 EUR.",
                        "Emergenza antincendio: punto di raccolta Piazzale Nord, portare "
                        "sempre la lista In-House aggiornata stampata dal PMS.",
                    ],
                ),
            ],
        ),
        DemoDocSpec(
            property_id=aurora.id,
            uploaded_by=mgr_aurora.id,
            title="Procedura Night Audit & Chiusura POS",
            filename="Night_Audit_Procedura.pdf",
            category=DocumentCategory.NIGHT_AUDIT,
            min_role=Role.FRONT_DESK,
            department="night_audit",
            pages=[
                (
                    "Night Audit - Pagina 1: Chiusura POS e Quadratura",
                    [
                        "1. Entro le ore 02:00 eseguire la chiusura giornaliera su entrambi "
                        "i terminali POS NEXI (codice operatore 04) e verificare il totale "
                        "con il report incassi del PMS.",
                        "2. Stampare il report Arrivi/Partenze e la lista Colazioni per il "
                        "reparto F&B prima di lanciare il cambio data contabile.",
                    ],
                ),
                (
                    "Night Audit - Pagina 2: Gestione No-Show",
                    [
                        "Alle 02:30 verificare eventuali arrivi non presentati senza preavviso. "
                        "Per tariffe Flex addebitare 1 notte di penale sulla carta a garanzia "
                        "e registrare la nota 'NO-SHOW ADDEBITATO' sulla prenotazione.",
                    ],
                ),
            ],
        ),
        DemoDocSpec(
            property_id=aurora.id,
            uploaded_by=mgr_aurora.id,
            title="Contratto Tour Operator Alpitour 2026",
            filename="Contratto_Alpitour_2026.pdf",
            category=DocumentCategory.CONTRACT_TO,
            min_role=Role.BACK_OFFICE,
            department="booking",
            partner_name="Alpitour",
            valid_from=date(2026, 1, 1),
            valid_to=today + timedelta(days=365),
            pages=[
                (
                    "Contratto Alpitour 2026 - Pagina 1: Allotment e Tariffe Nette",
                    [
                        "Codice contratto: ALPITOUR-NET-2026. Allotment garantito: 12 camere "
                        "Standard (118 EUR/notte BB netto) e 4 camere Superior (155 EUR/notte).",
                        "Release date: 14 giorni prima della data di arrivo. Dopo la release "
                        "le camere invendute rientrano automaticamente nella disponibilita hotel.",
                    ],
                ),
                (
                    "Contratto Alpitour 2026 - Pagina 2: Penali e Gratuita",
                    [
                        "Penali di cancellazione: nessuna penale fino a 14 giorni prima "
                        "dell'arrivo; 50% del soggiorno tra 13 e 7 giorni; 100% sotto i 7 giorni "
                        "o in caso di No-Show.",
                        "Gratuita gruppi: 1 persona gratuita ogni 25 paganti in camera doppia.",
                    ],
                ),
            ],
        ),
        DemoDocSpec(
            property_id=aurora.id,
            uploaded_by=mgr_aurora.id,
            title="Contratto Alpitour 2024 (Archivio Scaduto)",
            filename="Contratto_Alpitour_2024_Scaduto.pdf",
            category=DocumentCategory.CONTRACT_TO,
            min_role=Role.BACK_OFFICE,
            department="booking",
            partner_name="Alpitour",
            valid_from=date(2024, 1, 1),
            valid_to=date(2024, 12, 31),
            pages=[
                (
                    "Contratto Alpitour 2024 - SCADUTO",
                    [
                        "Vecchio contratto 2024 (ALPITOUR-OLD-2024): tariffa netta 98 EUR, "
                        "release 7 giorni. NON PIU VALIDO per la stagione corrente.",
                    ],
                )
            ],
        ),
        DemoDocSpec(
            property_id=aurora.id,
            uploaded_by=mgr_aurora.id,
            title="Corporate Rate Agreement — Acme Corp 2026 (EN)",
            filename="Corporate_Acme_2026_EN.pdf",
            category=DocumentCategory.CONTRACT_CORPORATE,
            min_role=Role.BACK_OFFICE,
            department="sales",
            partner_name="Acme Corp",
            valid_from=date(2026, 1, 1),
            valid_to=today + timedelta(days=200),
            pages=[
                (
                    "Acme Corp Corporate Agreement 2026 - Page 1: Rates & LRA",
                    [
                        "Rate Code: ACME_LRA_2026. Negotiated Last Room Availability (LRA) net "
                        "rates: Standard 145 EUR, Superior 185 EUR including breakfast and Wi-Fi.",
                        "Free cancellation until 18:00 on the day prior to arrival (24h policy).",
                    ],
                ),
                (
                    "Acme Corp Corporate Agreement 2026 - Page 2: VIP Benefits",
                    [
                        "Complimentary early check-in from 11:00 and late check-out until 14:00 "
                        "subject to availability. Dedicated corporate billing within 30 days.",
                    ],
                ),
            ],
        ),
        DemoDocSpec(
            property_id=aurora.id,
            uploaded_by=mgr_aurora.id,
            title="Accordo Riservato Fornitore Lavanderia LindoTech",
            filename="Accordo_Fornitore_Lavanderia.pdf",
            category=DocumentCategory.SUPPLIER,
            min_role=Role.MANAGER,
            department="management",
            partner_name="LindoTech Srl",
            valid_to=today + timedelta(days=20),
            pages=[
                (
                    "Accordo Riservato Direzione - LindoTech Srl",
                    [
                        "Listino riservato Direzione (codice LINDOTECH-MGR-2026): sconto "
                        "annuale 12% su biancheria camera e spugne. Rinnovo entro 20 giorni.",
                    ],
                )
            ],
        ),
        DemoDocSpec(
            property_id=sole.id,
            uploaded_by=mgr_sole.id,
            title="SOP Front Desk — Boutique Villa Sole",
            filename="SOP_Villa_Sole.pdf",
            category=DocumentCategory.SOP,
            min_role=Role.FRONT_DESK,
            department="front_desk",
            pages=[
                (
                    "Boutique Villa Sole - SOP Accoglienza Lago di Como",
                    [
                        "Accoglienza ospiti con welcome drink in terrazza vista lago. "
                        "Servizio navetta privata per il molo su prenotazione (cod. SOLE-BOAT).",
                    ],
                )
            ],
        ),
    ]

    for doc_spec in demo_docs:
        await _ensure_pdf_document(db, spec=doc_spec, storage=storage, embedder=embedder)

    return {
        "properties": 2,
        "users": 4,
        "rooms": len(aurora_rooms) + len(sole_rooms),
        "documents": len(demo_docs),
    }


async def _resolve_embedder() -> EmbeddingClient:
    settings = get_settings()
    local_client = LlamaServerEmbeddingClient(
        base_url=settings.llama_embed_url,
        expected_dim=settings.embedding_dim,
        timeout=5.0,
    )
    try:
        await local_client.embed_texts(["health check"])
        logger.info("Using live local llama-embed server at %s", settings.llama_embed_url)
        return local_client
    except Exception:
        logger.warning(
            "llama-embed at %s unreachable; falling back to local deterministic hash embeddings "
            "for demo seeding.",
            settings.llama_embed_url,
        )
        return DeterministicHashEmbeddingClient(dim=settings.embedding_dim)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = get_settings()
    storage = LocalFileStorage(settings.upload_dir)
    embedder = await _resolve_embedder()

    async with async_session_factory() as db:
        summary = await seed_demo_data(db, storage=storage, embedder=embedder)

    print("Demo seed completed:", summary)
    print(f"Demo accounts (password: {DEMO_PASSWORD}):")
    print("  - desk@aurora.it       (Front Desk  - Grand Hotel Aurora)")
    print("  - backoffice@aurora.it (Back Office - Grand Hotel Aurora & Boutique Villa Sole)")
    print("  - manager@aurora.it    (Manager     - Grand Hotel Aurora)")
    print("  - director@sole.it     (Manager     - Boutique Villa Sole)")


if __name__ == "__main__":
    asyncio.run(main())
