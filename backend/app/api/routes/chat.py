from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import PropertyContext, get_property_context
from app.core.database import get_db
from app.models.copilot import ChatSession
from app.models.enums import ChatMode
from app.schemas.copilot import (
    ChatMessageResponse,
    ChatSessionResponse,
    ChatStreamRequest,
    CitationResponse,
)
from app.services.copilot import get_or_create_session, stream_copilot_turn
from app.services.embeddings import EmbeddingClient, get_embedding_client
from app.services.llm import ChatLLMClient, get_chat_llm_client
from app.services.pms import PMSAdapter, get_pms_adapter

router = APIRouter(prefix="/properties/{property_id}/chat", tags=["chat"])


@router.post("/stream", operation_id="streamChat")
async def stream_chat(
    body: ChatStreamRequest,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    embedder: Annotated[EmbeddingClient, Depends(get_embedding_client)],
    llm: Annotated[ChatLLMClient, Depends(get_chat_llm_client)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> StreamingResponse:
    """Stream a grounded copilot answer with citations and Human-in-the-Loop ActionProposals."""
    session = await get_or_create_session(
        db,
        ctx=ctx,
        session_id=body.session_id,
        mode=body.mode,
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chat session not found",
        )

    event_stream = stream_copilot_turn(
        db=db,
        ctx=ctx,
        session=session,
        user_message_text=body.message.strip(),
        mode=body.mode,
        category=body.category,
        include_expired=body.include_expired,
        embedder=embedder,
        llm=llm,
        pms=pms,
    )
    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/sessions/{session_id}",
    response_model=ChatSessionResponse,
    operation_id="getChatSession",
)
async def get_chat_session(
    session_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ChatSessionResponse:
    """Get a chat session belonging to the current user in this property (otherwise 404)."""
    stmt = (
        select(ChatSession)
        .options(selectinload(ChatSession.messages))
        .where(
            ChatSession.id == session_id,
            ChatSession.property_id == ctx.property_id,
            ChatSession.user_id == ctx.user.id,
        )
    )
    session = (await db.execute(stmt)).scalar_one_or_none()
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chat session not found",
        )

    return ChatSessionResponse(
        id=session.id,
        property_id=session.property_id,
        mode=ChatMode(session.mode),
        created_at=session.created_at,
        messages=[
            ChatMessageResponse(
                id=m.id,
                session_id=m.session_id,
                role=m.role,
                content=m.content,
                citations=[CitationResponse.model_validate(c) for c in (m.citations or [])],
                confidence_score=m.confidence_score,
                unanswered=m.unanswered,
                latency_ms=m.latency_ms,
                created_at=m.created_at,
            )
            for m in session.messages
        ],
    )
