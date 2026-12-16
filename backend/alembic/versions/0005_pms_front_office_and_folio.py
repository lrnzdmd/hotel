"""Extend reservations with guest/rate columns and add folio_transactions table.

Revision ID: 0005_pms_front_office_and_folio
Revises: 0004_chat_actions_audit
Create Date: 2026-12-16 02:10:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_pms_front_office_and_folio"
down_revision: str | Sequence[str] | None = "0004_chat_actions_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    op.add_column("reservations", sa.Column("guest_email", sa.String(length=255), nullable=True))
    op.add_column("reservations", sa.Column("guest_phone", sa.String(length=50), nullable=True))
    op.add_column(
        "reservations",
        sa.Column("adults", sa.Integer(), nullable=False, server_default="2"),
    )
    op.add_column(
        "reservations",
        sa.Column("children", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "reservations",
        sa.Column(
            "nightly_rate",
            sa.Numeric(10, 2),
            nullable=False,
            server_default="180.00",
        ),
    )
    op.add_column(
        "reservations",
        sa.Column(
            "city_tax_per_night",
            sa.Numeric(10, 2),
            nullable=False,
            server_default="7.00",
        ),
    )

    if is_postgres:
        op.drop_constraint("ck_reservations_status", "reservations", type_="check")
        op.create_check_constraint(
            "ck_reservations_status",
            "reservations",
            "status IN ('confirmed', 'checked_in', 'checked_out', 'cancelled', 'no_show')",
        )
        op.create_check_constraint("ck_reservations_adults_positive", "reservations", "adults >= 1")
        op.create_check_constraint(
            "ck_reservations_children_non_negative", "reservations", "children >= 0"
        )
        op.create_check_constraint(
            "ck_reservations_nightly_rate_non_negative",
            "reservations",
            "nightly_rate >= 0",
        )
        op.create_check_constraint(
            "ck_reservations_city_tax_non_negative",
            "reservations",
            "city_tax_per_night >= 0",
        )

    op.create_table(
        "folio_transactions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reservation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("reservations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entry_type", sa.String(length=16), nullable=False),
        sa.Column("charge_category", sa.String(length=32), nullable=True),
        sa.Column("payment_method", sa.String(length=32), nullable=True),
        sa.Column("card_brand", sa.String(length=32), nullable=True),
        sa.Column("description", sa.String(length=300), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column(
            "posted_by",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("entry_type IN ('charge', 'payment')", name="ck_folio_entry_type"),
        sa.CheckConstraint(
            "charge_category IS NULL OR charge_category IN "
            "('room', 'breakfast', 'fnb', 'minibar', 'spa', 'city_tax', 'late_checkout', 'other')",
            name="ck_folio_charge_category",
        ),
        sa.CheckConstraint(
            "payment_method IS NULL OR payment_method IN "
            "('cash', 'card', 'bank_transfer', 'agency_voucher')",
            name="ck_folio_payment_method",
        ),
        sa.CheckConstraint(
            "card_brand IS NULL OR card_brand IN "
            "('visa', 'mastercard', 'amex', 'pagobancomat', 'other')",
            name="ck_folio_card_brand",
        ),
        sa.CheckConstraint("amount > 0", name="ck_folio_amount_positive"),
    )
    op.create_index("ix_folio_transactions_property_id", "folio_transactions", ["property_id"])
    op.create_index(
        "ix_folio_transactions_reservation_id", "folio_transactions", ["reservation_id"]
    )
    op.create_index("ix_folio_property_posted", "folio_transactions", ["property_id", "posted_at"])


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    op.drop_index("ix_folio_property_posted", table_name="folio_transactions")
    op.drop_index("ix_folio_transactions_reservation_id", table_name="folio_transactions")
    op.drop_index("ix_folio_transactions_property_id", table_name="folio_transactions")
    op.drop_table("folio_transactions")

    if is_postgres:
        op.drop_constraint("ck_reservations_city_tax_non_negative", "reservations", type_="check")
        op.drop_constraint(
            "ck_reservations_nightly_rate_non_negative", "reservations", type_="check"
        )
        op.drop_constraint("ck_reservations_children_non_negative", "reservations", type_="check")
        op.drop_constraint("ck_reservations_adults_positive", "reservations", type_="check")
        op.drop_constraint("ck_reservations_status", "reservations", type_="check")
        op.create_check_constraint(
            "ck_reservations_status",
            "reservations",
            "status IN ('confirmed', 'checked_in', 'checked_out')",
        )

    op.drop_column("reservations", "city_tax_per_night")
    op.drop_column("reservations", "nightly_rate")
    op.drop_column("reservations", "children")
    op.drop_column("reservations", "adults")
    op.drop_column("reservations", "guest_phone")
    op.drop_column("reservations", "guest_email")
