from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy import true as sa_true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import Role
from app.models.user import utcnow

if TYPE_CHECKING:
    from app.models.user import User


class Property(Base):
    __tablename__ = "properties"
    __table_args__ = (
        CheckConstraint("star_rating >= 1 AND star_rating <= 5", name="ck_properties_star_rating"),
        CheckConstraint("city_tax_per_night >= 0", name="ck_properties_city_tax_non_negative"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    star_rating: Mapped[int] = mapped_column(SmallInteger, default=4, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Rome", nullable=False)
    default_language: Mapped[str] = mapped_column(String(10), default="it", nullable=False)
    # Tassa di soggiorno: every Comune sets its own rate, cap and exemptions.
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    city_tax_per_night: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), default=Decimal("0.00"), server_default="0", nullable=False
    )
    city_tax_max_nights: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    city_tax_children_exempt: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa_true(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    memberships: Mapped[list[Membership]] = relationship(
        back_populates="hotel_property",
        cascade="all, delete-orphan",
    )


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "property_id", name="uq_memberships_user_property"),
        CheckConstraint(
            "role IN ('front_desk', 'back_office', 'manager')",
            name="ck_memberships_role",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(32), default=Role.FRONT_DESK.value, nullable=False)
    department: Mapped[str] = mapped_column(String(100), default="front_desk", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    user: Mapped[User] = relationship(back_populates="memberships")
    hotel_property: Mapped[Property] = relationship(back_populates="memberships")

    @property
    def role_enum(self) -> Role:
        return Role(self.role)
