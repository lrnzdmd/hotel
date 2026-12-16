"""Create chat_sessions, chat_messages, action_proposals, and audit_events tables.

Revision ID: 0004_chat_actions_audit
Revises: 0003_mini_pms
Create Date: 2026-12-15 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0004_chat_actions_audit"
down_revision: str | Sequence[str] | None = "0003_mini_pms"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"
    json_type: sa.types.TypeEngine[object] = JSONB() if is_postgres else sa.JSON()

    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mode", sa.String(length=32), nullable=False, server_default="assistant"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "mode IN ('sop', 'contracts', 'assistant')",
            name="ck_chat_sessions_mode",
        ),
    )
    op.create_index("ix_chat_sessions_property_id", "chat_sessions", ["property_id"])
    op.create_index("ix_chat_sessions_user_id", "chat_sessions", ["user_id"])
    op.create_index(
        "ix_chat_sessions_property_user",
        "chat_sessions",
        ["property_id", "user_id", "created_at"],
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "session_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("department", sa.String(length=100), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations", json_type, nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("unanswered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
    )
    op.create_index("ix_chat_messages_session_id", "chat_messages", ["session_id"])
    op.create_index("ix_chat_messages_property_id", "chat_messages", ["property_id"])
    op.create_index(
        "ix_chat_messages_property_created",
        "chat_messages",
        ["property_id", "created_at"],
    )
    op.create_index(
        "ix_chat_messages_property_unanswered",
        "chat_messages",
        ["property_id", "unanswered"],
    )

    op.create_table(
        "action_proposals",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("chat_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "proposed_by",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("payload", json_type, nullable=False),
        sa.Column("summary_text", sa.String(length=500), nullable=False),
        sa.Column(
            "requires_manager_approval",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="proposed"),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column(
            "confirmed_by",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", json_type, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "property_id",
            "idempotency_key",
            name="uq_action_proposals_idempotency",
        ),
        sa.CheckConstraint(
            "action_type IN ('move_guest_room', 'create_ticket', 'request_upgrade_approval')",
            name="ck_action_proposals_action_type",
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'pending_approval', 'executed', 'rejected', 'expired')",
            name="ck_action_proposals_status",
        ),
    )
    op.create_index("ix_action_proposals_property_id", "action_proposals", ["property_id"])
    op.create_index("ix_action_proposals_message_id", "action_proposals", ["message_id"])
    op.create_index("ix_action_proposals_proposed_by", "action_proposals", ["proposed_by"])
    op.create_index(
        "ix_action_proposals_property_status",
        "action_proposals",
        ["property_id", "status", "created_at"],
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "actor_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("metadata", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_events_property_id", "audit_events", ["property_id"])
    op.create_index("ix_audit_events_actor_id", "audit_events", ["actor_id"])
    op.create_index(
        "ix_audit_events_property_created",
        "audit_events",
        ["property_id", "created_at"],
    )
    op.create_index(
        "ix_audit_events_property_type",
        "audit_events",
        ["property_id", "event_type"],
    )


def downgrade() -> None:
    op.drop_index("ix_audit_events_property_type", table_name="audit_events")
    op.drop_index("ix_audit_events_property_created", table_name="audit_events")
    op.drop_index("ix_audit_events_actor_id", table_name="audit_events")
    op.drop_index("ix_audit_events_property_id", table_name="audit_events")
    op.drop_table("audit_events")

    op.drop_index("ix_action_proposals_property_status", table_name="action_proposals")
    op.drop_index("ix_action_proposals_proposed_by", table_name="action_proposals")
    op.drop_index("ix_action_proposals_message_id", table_name="action_proposals")
    op.drop_index("ix_action_proposals_property_id", table_name="action_proposals")
    op.drop_table("action_proposals")

    op.drop_index("ix_chat_messages_property_unanswered", table_name="chat_messages")
    op.drop_index("ix_chat_messages_property_created", table_name="chat_messages")
    op.drop_index("ix_chat_messages_property_id", table_name="chat_messages")
    op.drop_index("ix_chat_messages_session_id", table_name="chat_messages")
    op.drop_table("chat_messages")

    op.drop_index("ix_chat_sessions_property_user", table_name="chat_sessions")
    op.drop_index("ix_chat_sessions_user_id", table_name="chat_sessions")
    op.drop_index("ix_chat_sessions_property_id", table_name="chat_sessions")
    op.drop_table("chat_sessions")
