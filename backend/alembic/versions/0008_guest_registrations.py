"""Guest registrations (schede ospite / Alloggiati) filled from document scans.

Revision ID: 0008_guest_registrations
Revises: 0007_folio_storni_night_audit
Create Date: 2026-12-19 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_guest_registrations"
down_revision: str | Sequence[str] | None = "0007_folio_storni_night_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DOC_TYPES = ("passport", "id_card", "driving_license", "residence_permit", "other")
_SOURCES = ("scan", "manual")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.create_table(
        "guest_registrations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column("reservation_id", sa.Uuid(), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("sex", sa.String(length=1), nullable=True),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column("birth_place", sa.String(length=120), nullable=True),
        sa.Column("birth_country", sa.String(length=80), nullable=True),
        sa.Column("citizenship", sa.String(length=80), nullable=True),
        sa.Column("document_type", sa.String(length=24), nullable=True),
        sa.Column("document_number", sa.String(length=40), nullable=True),
        sa.Column("document_issuer", sa.String(length=120), nullable=True),
        sa.Column("document_expiry", sa.Date(), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("sex IS NULL OR sex IN ('M', 'F')", name="ck_guest_registrations_sex"),
        sa.CheckConstraint(
            f"document_type IS NULL OR document_type IN ({_in(_DOC_TYPES)})",
            name="ck_guest_registrations_document_type",
        ),
        sa.CheckConstraint(f"source IN ({_in(_SOURCES)})", name="ck_guest_registrations_source"),
        sa.ForeignKeyConstraint(["property_id"], ["properties.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reservation_id"], ["reservations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_guest_registrations_property_id", "guest_registrations", ["property_id"])
    op.create_index(
        "ix_guest_registrations_reservation_id", "guest_registrations", ["reservation_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_guest_registrations_reservation_id", table_name="guest_registrations")
    op.drop_index("ix_guest_registrations_property_id", table_name="guest_registrations")
    op.drop_table("guest_registrations")
