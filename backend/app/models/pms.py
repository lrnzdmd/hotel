from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import (
    CardBrand,
    ChargeCategory,
    FolioEntryType,
    GuestDocumentType,
    GuestRegistrationSource,
    HousekeepingStatus,
    PaymentMethod,
    ReservationSource,
    ReservationStatus,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)
from app.models.user import utcnow

if TYPE_CHECKING:
    from app.models.property import Property
    from app.models.user import User

_ROOM_CATS_SQL = ", ".join(f"'{c.value}'" for c in RoomCategory)
_HK_STATUS_SQL = ", ".join(f"'{s.value}'" for s in HousekeepingStatus)
_RES_SRC_SQL = ", ".join(f"'{s.value}'" for s in ReservationSource)
_RES_STATUS_SQL = ", ".join(f"'{s.value}'" for s in ReservationStatus)
_TICKET_DEPT_SQL = ", ".join(f"'{d.value}'" for d in TicketDepartment)
_TICKET_PRIO_SQL = ", ".join(f"'{p.value}'" for p in TicketPriority)
_TICKET_STATUS_SQL = ", ".join(f"'{s.value}'" for s in TicketStatus)
_FOLIO_TYPE_SQL = ", ".join(f"'{t.value}'" for t in FolioEntryType)
_CHARGE_CAT_SQL = ", ".join(f"'{c.value}'" for c in ChargeCategory)
_PAY_METHOD_SQL = ", ".join(f"'{m.value}'" for m in PaymentMethod)
_CARD_BRAND_SQL = ", ".join(f"'{b.value}'" for b in CardBrand)
_GUEST_DOC_SQL = ", ".join(f"'{d.value}'" for d in GuestDocumentType)
_GUEST_SRC_SQL = ", ".join(f"'{s.value}'" for s in GuestRegistrationSource)


class Room(Base):
    __tablename__ = "rooms"
    __table_args__ = (
        UniqueConstraint("property_id", "number", name="uq_rooms_property_number"),
        CheckConstraint(f"category IN ({_ROOM_CATS_SQL})", name="ck_rooms_category"),
        CheckConstraint(
            f"housekeeping_status IN ({_HK_STATUS_SQL})",
            name="ck_rooms_housekeeping_status",
        ),
        CheckConstraint("base_rate >= 0", name="ck_rooms_base_rate_non_negative"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    number: Mapped[str] = mapped_column(String(20), nullable=False)
    floor: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    category: Mapped[str] = mapped_column(
        String(32), default=RoomCategory.STANDARD.value, nullable=False
    )
    housekeeping_status: Mapped[str] = mapped_column(
        String(32), default=HousekeepingStatus.CLEAN.value, nullable=False
    )
    base_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("150.00"), nullable=False
    )

    hotel_property: Mapped[Property] = relationship()
    reservations: Mapped[list[Reservation]] = relationship(back_populates="room")
    tickets: Mapped[list[ServiceTicket]] = relationship(back_populates="room")


class Reservation(Base):
    __tablename__ = "reservations"
    __table_args__ = (
        CheckConstraint(f"source IN ({_RES_SRC_SQL})", name="ck_reservations_source"),
        CheckConstraint(f"status IN ({_RES_STATUS_SQL})", name="ck_reservations_status"),
        CheckConstraint("check_out > check_in", name="ck_reservations_date_order"),
        CheckConstraint("adults >= 1", name="ck_reservations_adults_positive"),
        CheckConstraint("children >= 0", name="ck_reservations_children_non_negative"),
        CheckConstraint("nightly_rate >= 0", name="ck_reservations_nightly_rate_non_negative"),
        CheckConstraint(
            "city_tax_per_night >= 0",
            name="ck_reservations_city_tax_non_negative",
        ),
        Index("ix_reservations_property_dates", "property_id", "status", "check_in", "check_out"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    guest_name: Mapped[str] = mapped_column(String(200), nullable=False)
    guest_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    guest_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    adults: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    children: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    room_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("rooms.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    check_in: Mapped[date] = mapped_column(Date, nullable=False)
    check_out: Mapped[date] = mapped_column(Date, nullable=False)
    source: Mapped[str] = mapped_column(
        String(32), default=ReservationSource.DIRECT.value, nullable=False
    )
    partner_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    rate_plan: Mapped[str] = mapped_column(String(120), default="BAR", nullable=False)
    nightly_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("180.00"), nullable=False
    )
    city_tax_per_night: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("7.00"), nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default=ReservationStatus.CONFIRMED.value, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    hotel_property: Mapped[Property] = relationship()
    room: Mapped[Room | None] = relationship(back_populates="reservations")
    folio_entries: Mapped[list[FolioTransaction]] = relationship(
        back_populates="reservation",
        cascade="all, delete-orphan",
        order_by="FolioTransaction.posted_at.asc()",
    )


class FolioTransaction(Base):
    __tablename__ = "folio_transactions"
    __table_args__ = (
        CheckConstraint(f"entry_type IN ({_FOLIO_TYPE_SQL})", name="ck_folio_entry_type"),
        CheckConstraint(
            f"charge_category IS NULL OR charge_category IN ({_CHARGE_CAT_SQL})",
            name="ck_folio_charge_category",
        ),
        CheckConstraint(
            f"payment_method IS NULL OR payment_method IN ({_PAY_METHOD_SQL})",
            name="ck_folio_payment_method",
        ),
        CheckConstraint(
            f"card_brand IS NULL OR card_brand IN ({_CARD_BRAND_SQL})",
            name="ck_folio_card_brand",
        ),
        CheckConstraint("amount > 0", name="ck_folio_amount_positive"),
        Index("ix_folio_property_posted", "property_id", "posted_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    reservation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reservations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False)
    charge_category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payment_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    card_brand: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    # Storno of a specific line (adjustment of a charge, refund of a payment).
    reverses_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("folio_transactions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    posted_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    reservation: Mapped[Reservation] = relationship(back_populates="folio_entries")
    poster: Mapped[User | None] = relationship()


class ServiceTicket(Base):
    __tablename__ = "service_tickets"
    __table_args__ = (
        CheckConstraint(f"department IN ({_TICKET_DEPT_SQL})", name="ck_service_tickets_dept"),
        CheckConstraint(f"priority IN ({_TICKET_PRIO_SQL})", name="ck_service_tickets_priority"),
        CheckConstraint(f"status IN ({_TICKET_STATUS_SQL})", name="ck_service_tickets_status"),
        Index("ix_service_tickets_property_status", "property_id", "status", "department"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    room_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("rooms.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    department: Mapped[str] = mapped_column(
        String(32), default=TicketDepartment.HOUSEKEEPING.value, nullable=False
    )
    priority: Mapped[str] = mapped_column(
        String(32), default=TicketPriority.NORMAL.value, nullable=False
    )
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=TicketStatus.OPEN.value, nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    hotel_property: Mapped[Property] = relationship()
    room: Mapped[Room] = relationship(back_populates="tickets")
    creator: Mapped[User | None] = relationship()


class NightAudit(Base):
    """A closed business day (chiusura giornata / night audit) with its report snapshot."""

    __tablename__ = "night_audits"
    __table_args__ = (
        UniqueConstraint("property_id", "business_date", name="uq_night_audits_property_date"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    closed_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    closed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=dict, nullable=False
    )

    closer: Mapped[User | None] = relationship()


class GuestRegistration(Base):
    """Guest identity record for the police registration (schedina Alloggiati).

    Only the fields the law requires are kept (never the document image) and the rows are
    purged automatically once the stay is over and the retention period has passed.
    """

    __tablename__ = "guest_registrations"
    __table_args__ = (
        CheckConstraint("sex IS NULL OR sex IN ('M', 'F')", name="ck_guest_registrations_sex"),
        CheckConstraint(
            f"document_type IS NULL OR document_type IN ({_GUEST_DOC_SQL})",
            name="ck_guest_registrations_document_type",
        ),
        CheckConstraint(f"source IN ({_GUEST_SRC_SQL})", name="ck_guest_registrations_source"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    reservation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reservations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    is_primary: Mapped[bool] = mapped_column(default=False, nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    sex: Mapped[str | None] = mapped_column(String(1), nullable=True)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    birth_place: Mapped[str | None] = mapped_column(String(120), nullable=True)
    birth_country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    citizenship: Mapped[str | None] = mapped_column(String(80), nullable=True)
    document_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    document_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    document_issuer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    document_expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    source: Mapped[str] = mapped_column(
        String(16), default=GuestRegistrationSource.MANUAL.value, nullable=False
    )
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
