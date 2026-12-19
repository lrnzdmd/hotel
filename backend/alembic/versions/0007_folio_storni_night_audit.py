"""Folio storni/sconti (adjustment & refund entries) and night audit (chiusura giornata).

Revision ID: 0007_folio_storni_night_audit
Revises: 0006_extended_copilot_actions
Create Date: 2026-12-19 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_folio_storni_night_audit"
down_revision: str | Sequence[str] | None = "0006_extended_copilot_actions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_ENTRY_TYPES = ("charge", "payment")
_NEW_ENTRY_TYPES = (*_OLD_ENTRY_TYPES, "adjustment", "refund")

_OLD_ACTION_TYPES = (
    "move_guest_room",
    "create_ticket",
    "request_upgrade_approval",
    "check_in",
    "check_out",
    "create_reservation",
    "update_reservation",
    "cancel_reservation",
    "mark_no_show",
    "late_checkout",
    "post_folio_charge",
    "record_payment",
    "update_housekeeping",
    "update_ticket_status",
)
_NEW_ACTION_TYPES = (*_OLD_ACTION_TYPES, "folio_adjustment", "close_business_day")


def _sql_list(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _replace_check(table: str, name: str, column: str, values: Sequence[str]) -> None:
    with op.batch_alter_table(table) as batch:
        batch.drop_constraint(name, type_="check")
        batch.create_check_constraint(name, f"{column} IN ({_sql_list(values)})")


def upgrade() -> None:
    with op.batch_alter_table("folio_transactions") as batch:
        batch.add_column(sa.Column("reverses_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("reason", sa.String(length=300), nullable=True))
        batch.create_foreign_key(
            "fk_folio_transactions_reverses_id",
            "folio_transactions",
            ["reverses_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_folio_transactions_reverses_id", "folio_transactions", ["reverses_id"])
    _replace_check("folio_transactions", "ck_folio_entry_type", "entry_type", _NEW_ENTRY_TYPES)
    _replace_check(
        "action_proposals", "ck_action_proposals_action_type", "action_type", _NEW_ACTION_TYPES
    )

    op.create_table(
        "night_audits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "summary",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["property_id"], ["properties.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["closed_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("property_id", "business_date", name="uq_night_audits_property_date"),
    )
    op.create_index("ix_night_audits_property_id", "night_audits", ["property_id"])


def downgrade() -> None:
    op.drop_index("ix_night_audits_property_id", table_name="night_audits")
    op.drop_table("night_audits")

    proposals = sa.table("action_proposals", sa.column("action_type", sa.String))
    op.execute(proposals.delete().where(proposals.c.action_type.not_in(_OLD_ACTION_TYPES)))
    _replace_check(
        "action_proposals", "ck_action_proposals_action_type", "action_type", _OLD_ACTION_TYPES
    )

    folio = sa.table("folio_transactions", sa.column("entry_type", sa.String))
    op.execute(folio.delete().where(folio.c.entry_type.not_in(_OLD_ENTRY_TYPES)))
    _replace_check("folio_transactions", "ck_folio_entry_type", "entry_type", _OLD_ENTRY_TYPES)
    op.drop_index("ix_folio_transactions_reverses_id", table_name="folio_transactions")
    with op.batch_alter_table("folio_transactions") as batch:
        batch.drop_constraint("fk_folio_transactions_reverses_id", type_="foreignkey")
        batch.drop_column("reason")
        batch.drop_column("reverses_id")
