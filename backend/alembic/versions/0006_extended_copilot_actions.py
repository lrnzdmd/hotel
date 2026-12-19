"""Allow the extended set of Copilot Human-in-the-Loop action types.

Revision ID: 0006_extended_copilot_actions
Revises: 0005_pms_front_office_and_folio
Create Date: 2026-12-19 08:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_extended_copilot_actions"
down_revision: str | Sequence[str] | None = "0005_pms_front_office_and_folio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_TYPES = ("move_guest_room", "create_ticket", "request_upgrade_approval")
_NEW_TYPES = (
    *_OLD_TYPES,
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
_CONSTRAINT = "ck_action_proposals_action_type"


def _sql_list(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _replace_constraint(values: Sequence[str]) -> None:
    with op.batch_alter_table("action_proposals") as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, f"action_type IN ({_sql_list(values)})")


def upgrade() -> None:
    _replace_constraint(_NEW_TYPES)


def downgrade() -> None:
    # Proposals of the new types cannot be represented in the old schema.
    proposals = sa.table("action_proposals", sa.column("action_type", sa.String))
    op.execute(proposals.delete().where(proposals.c.action_type.not_in(_OLD_TYPES)))
    _replace_constraint(_OLD_TYPES)
