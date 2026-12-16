from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import ActionProposalStatus, ActionType, ChatMode, DocumentCategory


class ChatStreamRequest(BaseModel):
    message: str = Field(min_length=2, max_length=2000)
    session_id: UUID | None = None
    mode: ChatMode = ChatMode.ASSISTANT
    category: DocumentCategory | None = None
    include_expired: bool = False


class CitationResponse(BaseModel):
    chunk_id: str
    document_id: str
    document_title: str
    filename: str
    page_number: int
    excerpt: str
    is_expired: bool
    score: float


class ActionProposalResponse(BaseModel):
    id: UUID
    property_id: UUID
    message_id: UUID | None
    proposed_by: UUID
    action_type: ActionType
    payload: dict[str, Any]
    summary_text: str
    requires_manager_approval: bool
    status: ActionProposalStatus
    idempotency_key: str
    confirmed_by: UUID | None
    confirmed_at: datetime | None
    result: dict[str, Any] | None
    created_at: datetime


class ChatMessageResponse(BaseModel):
    id: UUID
    session_id: UUID
    role: str
    content: str
    citations: list[CitationResponse]
    confidence_score: float | None
    unanswered: bool
    latency_ms: int | None
    created_at: datetime


class ChatSessionResponse(BaseModel):
    id: UUID
    property_id: UUID
    mode: ChatMode
    created_at: datetime
    messages: list[ChatMessageResponse]
