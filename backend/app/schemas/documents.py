from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import DocumentCategory, DocumentStatus, Role


class DocumentResponse(BaseModel):
    id: UUID
    property_id: UUID
    title: str
    filename: str
    content_type: str
    category: DocumentCategory
    min_role: Role
    department: str
    partner_name: str | None
    valid_from: date | None
    valid_to: date | None
    is_expired: bool
    status: DocumentStatus
    page_count: int
    error_message: str | None
    created_at: datetime
    archived_at: datetime | None


class DocumentUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=255)
    category: DocumentCategory | None = None
    min_role: Role | None = None
    department: str | None = Field(default=None, min_length=2, max_length=100)
    partner_name: str | None = Field(default=None, max_length=200)
    valid_from: date | None = None
    valid_to: date | None = None


class SearchHitResponse(BaseModel):
    chunk_id: UUID
    document_id: UUID
    document_title: str
    filename: str
    category: DocumentCategory
    partner_name: str | None
    valid_to: date | None
    is_expired: bool
    page_number: int
    excerpt: str
    score: float
    semantic_score: float
    lexical_score: float


class SearchResponse(BaseModel):
    query: str
    results: list[SearchHitResponse]
    total: int
    latency_ms: int
