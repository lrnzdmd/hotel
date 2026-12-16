"""Create Mini-PMS tables: rooms, reservations, and service_tickets.

Revision ID: 0003_mini_pms
Revises: 0002_documents_and_chunks
Create Date: 2026-12-15 22:55:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_mini_pms"
down_revision: str | Sequence[str] | None = "0002_documents_and_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rooms",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.String(length=20), nullable=False),
        sa.Column("floor", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="standard"),
        sa.Column(
            "housekeeping_status",
            sa.String(length=32),
            nullable=False,
            server_default="clean",
        ),
        sa.Column("base_rate", sa.Numeric(10, 2), nullable=False, server_default="150.00"),
        sa.UniqueConstraint("property_id", "number", name="uq_rooms_property_number"),
        sa.CheckConstraint(
            "category IN ('standard', 'superior', 'deluxe', 'suite')",
            name="ck_rooms_category",
        ),
        sa.CheckConstraint(
            "housekeeping_status IN ('clean', 'dirty', 'inspecting', 'out_of_order')",
            name="ck_rooms_housekeeping_status",
        ),
        sa.CheckConstraint("base_rate >= 0", name="ck_rooms_base_rate_non_negative"),
    )
    op.create_index("ix_rooms_property_id", "rooms", ["property_id"], unique=False)

    op.create_table(
        "reservations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("guest_name", sa.String(length=200), nullable=False),
        sa.Column(
            "room_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("rooms.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("check_in", sa.Date(), nullable=False),
        sa.Column("check_out", sa.Date(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="direct"),
        sa.Column("partner_name", sa.String(length=200), nullable=True),
        sa.Column("rate_plan", sa.String(length=120), nullable=False, server_default="BAR"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="confirmed"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('direct', 'ota', 'to', 'corporate', 'mice')",
            name="ck_reservations_source",
        ),
        sa.CheckConstraint(
            "status IN ('confirmed', 'checked_in', 'checked_out')",
            name="ck_reservations_status",
        ),
        sa.CheckConstraint("check_out > check_in", name="ck_reservations_date_order"),
    )
    op.create_index("ix_reservations_property_id", "reservations", ["property_id"], unique=False)
    op.create_index("ix_reservations_room_id", "reservations", ["room_id"], unique=False)
    op.create_index(
        "ix_reservations_property_dates",
        "reservations",
        ["property_id", "status", "check_in", "check_out"],
        unique=False,
    )

    op.create_table(
        "service_tickets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "room_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("rooms.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "department",
            sa.String(length=32),
            nullable=False,
            server_default="housekeeping",
        ),
        sa.Column("priority", sa.String(length=32), nullable=False, server_default="normal"),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
        sa.Column(
            "created_by",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "department IN ('housekeeping', 'maintenance')",
            name="ck_service_tickets_dept",
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')",
            name="ck_service_tickets_priority",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'done')",
            name="ck_service_tickets_status",
        ),
    )
    op.create_index(
        "ix_service_tickets_property_id", "service_tickets", ["property_id"], unique=False
    )
    op.create_index("ix_service_tickets_room_id", "service_tickets", ["room_id"], unique=False)
    op.create_index(
        "ix_service_tickets_property_status",
        "service_tickets",
        ["property_id", "status", "department"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_service_tickets_property_status", table_name="service_tickets")
    op.drop_index("ix_service_tickets_room_id", table_name="service_tickets")
    op.drop_index("ix_service_tickets_property_id", table_name="service_tickets")
    op.drop_table("service_tickets")

    op.drop_index("ix_reservations_property_dates", table_name="reservations")
    op.drop_index("ix_reservations_room_id", table_name="reservations")
    op.drop_index("ix_reservations_property_id", table_name="reservations")
    op.drop_table("reservations")

    op.drop_index("ix_rooms_property_id", table_name="rooms")
    op.drop_table("rooms")
