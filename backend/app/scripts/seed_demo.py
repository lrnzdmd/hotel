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
    DocumentCategory,
    DocumentStatus,
    HousekeepingStatus,
    ReservationSource,
    ReservationStatus,
    Role,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)
from app.models.pms import Reservation, Room, ServiceTicket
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
    prop = Property(name=name, code=code, star_rating=star_rating)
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

    # Seed realistic reservations on Aurora & Villa Sole (idempotent by guest_name + property)
    demo_reservations = [
        (
            aurora.id,
            "Mario Rossi",
            aurora_rooms["203"].id,
            today - timedelta(days=1),
            today + timedelta(days=2),
            ReservationSource.DIRECT,
            None,
            "BB_FLEX",
            "Preferenza camera silenziosa piano alto. Ha segnalato rumore condizionatore.",
            ReservationStatus.CHECKED_IN,
        ),
        (
            aurora.id,
            "Laura & Marco Bianchi",
            aurora_rooms["201"].id,
            today - timedelta(days=2),
            today + timedelta(days=1),
            ReservationSource.TO,
            "Alpitour",
            "ALPITOUR-NET-2026",
            "Mezza pensione inclusa",
            ReservationStatus.CHECKED_IN,
        ),
        (
            aurora.id,
            "James Miller",
            aurora_rooms["301"].id,
            today,
            today + timedelta(days=3),
            ReservationSource.CORPORATE,
            "Acme Corp",
            "ACME_LRA_2026",
            "Early check-in richiesto",
            ReservationStatus.CHECKED_IN,
        ),
        (
            sole.id,
            "Chiara Lombardi",
            sole_rooms["201"].id,
            today,
            today + timedelta(days=2),
            ReservationSource.OTA,
            "Booking.com",
            "BAR_RO",
            "Vista lago",
            ReservationStatus.CHECKED_IN,
        ),
    ]
    for prop_id, guest, room_id, ci, co, src, partner, plan, notes, st in demo_reservations:
        exists = (
            await db.execute(
                select(Reservation).where(
                    Reservation.property_id == prop_id,
                    Reservation.guest_name == guest,
                )
            )
        ).scalar_one_or_none()
        if exists is None:
            db.add(
                Reservation(
                    property_id=prop_id,
                    guest_name=guest,
                    room_id=room_id,
                    check_in=ci,
                    check_out=co,
                    source=src.value,
                    partner_name=partner,
                    rate_plan=plan,
                    notes=notes,
                    status=st.value,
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

    for spec in demo_docs:
        await _ensure_pdf_document(db, spec=spec, storage=storage, embedder=embedder)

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
