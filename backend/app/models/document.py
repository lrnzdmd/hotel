from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    TypeDecorator,
    Uuid,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import DocumentCategory, DocumentStatus, Role
from app.models.user import utcnow

if TYPE_CHECKING:
    from app.models.property import Property
    from app.models.user import User


class EmbeddingVector(TypeDecorator[list[float]]):
    """Stores embeddings as native pgvector `vector(dim)` on PostgreSQL, JSON on SQLite."""

    impl = JSON
    cache_ok = True

    def __init__(self, dim: int = 1024) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect: Dialect) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(JSON())


class SearchTSVector(TypeDecorator[str]):
    """Stores FTS vectors as native PostgreSQL `tsvector`, plain Text on SQLite."""

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(TSVECTOR())
        return dialect.type_descriptor(Text())


_CATEGORIES_SQL = ", ".join(f"'{c.value}'" for c in DocumentCategory)
_ROLES_SQL = ", ".join(f"'{r.value}'" for r in Role)
_STATUSES_SQL = ", ".join(f"'{s.value}'" for s in DocumentStatus)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(f"category IN ({_CATEGORIES_SQL})", name="ck_documents_category"),
        CheckConstraint(f"min_role IN ({_ROLES_SQL})", name="ck_documents_min_role"),
        CheckConstraint(f"status IN ({_STATUSES_SQL})", name="ck_documents_status"),
        Index("ix_documents_property_acl", "property_id", "min_role", "status", "archived_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)

    category: Mapped[str] = mapped_column(
        String(32), default=DocumentCategory.SOP.value, nullable=False
    )
    min_role: Mapped[str] = mapped_column(
        String(32), default=Role.FRONT_DESK.value, nullable=False
    )
    department: Mapped[str] = mapped_column(String(100), default="front_desk", nullable=False)
    partner_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)

    status: Mapped[str] = mapped_column(
        String(32), default=DocumentStatus.PENDING.value, nullable=False
    )
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    uploaded_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    hotel_property: Mapped[Property] = relationship()
    uploader: Mapped[User | None] = relationship()
    chunks: Mapped[list[DocumentChunk]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        Index("ix_document_chunks_doc_idx", "document_id", "chunk_index", unique=True),
        Index("ix_document_chunks_property_doc", "property_id", "document_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    property_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVector(1024), nullable=True)
    search_tsv: Mapped[str | None] = mapped_column(SearchTSVector(), nullable=True)

    document: Mapped[Document] = relationship(back_populates="chunks")
