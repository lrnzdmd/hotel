"""Create documents and document_chunks tables with pgvector HNSW and GIN FTS indexes.

Revision ID: 0002_documents_and_chunks
Revises: 0001_auth_and_properties
Create Date: 2026-12-15 22:45:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import TSVECTOR

revision: str = "0002_documents_and_chunks"
down_revision: str | Sequence[str] | None = "0001_auth_and_properties"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    if is_postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="sop"),
        sa.Column("min_role", sa.String(length=32), nullable=False, server_default="front_desk"),
        sa.Column("department", sa.String(length=100), nullable=False, server_default="front_desk"),
        sa.Column("partner_name", sa.String(length=200), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "uploaded_by",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "category IN ('sop', 'night_audit', 'emergency', 'contract_to', "
            "'contract_corporate', 'contract_mice', 'compliance', 'supplier')",
            name="ck_documents_category",
        ),
        sa.CheckConstraint(
            "min_role IN ('front_desk', 'back_office', 'manager')",
            name="ck_documents_min_role",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'indexing', 'ready', 'failed')",
            name="ck_documents_status",
        ),
        sa.UniqueConstraint("storage_path", name="uq_documents_storage_path"),
    )
    op.create_index("ix_documents_property_id", "documents", ["property_id"], unique=False)
    op.create_index("ix_documents_sha256", "documents", ["sha256"], unique=False)
    op.create_index("ix_documents_valid_to", "documents", ["valid_to"], unique=False)
    op.create_index(
        "ix_documents_property_acl",
        "documents",
        ["property_id", "min_role", "status", "archived_at"],
        unique=False,
    )

    embedding_type: sa.types.TypeEngine[object] = Vector(1024) if is_postgres else sa.JSON()
    tsv_type: sa.types.TypeEngine[object] = TSVECTOR() if is_postgres else sa.Text()

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "property_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("embedding", embedding_type, nullable=True),
        sa.Column("search_tsv", tsv_type, nullable=True),
    )
    op.create_index("ix_document_chunks_document_id", "document_chunks", ["document_id"])
    op.create_index("ix_document_chunks_property_id", "document_chunks", ["property_id"])
    op.create_index(
        "ix_document_chunks_doc_idx",
        "document_chunks",
        ["document_id", "chunk_index"],
        unique=True,
    )
    op.create_index(
        "ix_document_chunks_property_doc",
        "document_chunks",
        ["property_id", "document_id"],
        unique=False,
    )

    if is_postgres:
        op.execute(
            "CREATE INDEX ix_document_chunks_embedding_hnsw "
            "ON document_chunks USING hnsw (embedding vector_cosine_ops)"
        )
        op.execute(
            "CREATE INDEX ix_document_chunks_search_tsv_gin "
            "ON document_chunks USING gin (search_tsv)"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_document_chunks_search_tsv_gin")
        op.execute("DROP INDEX IF EXISTS ix_document_chunks_embedding_hnsw")

    op.drop_index("ix_document_chunks_property_doc", table_name="document_chunks")
    op.drop_index("ix_document_chunks_doc_idx", table_name="document_chunks")
    op.drop_index("ix_document_chunks_property_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_document_id", table_name="document_chunks")
    op.drop_table("document_chunks")

    op.drop_index("ix_documents_property_acl", table_name="documents")
    op.drop_index("ix_documents_valid_to", table_name="documents")
    op.drop_index("ix_documents_sha256", table_name="documents")
    op.drop_index("ix_documents_property_id", table_name="documents")
    op.drop_table("documents")
