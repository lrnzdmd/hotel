from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PropertyContext, get_property_context
from app.core.database import get_db
from app.models.enums import DocumentCategory
from app.schemas.documents import SearchHitResponse, SearchResponse
from app.services.embeddings import EmbeddingClient, get_embedding_client
from app.services.search import hybrid_search_documents

router = APIRouter(prefix="/properties/{property_id}/search", tags=["search"])


@router.get("/", response_model=SearchResponse, operation_id="searchDocuments")
async def search_documents(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    embedder: Annotated[EmbeddingClient, Depends(get_embedding_client)],
    q: Annotated[str, Query(min_length=2, max_length=500)],
    category: DocumentCategory | None = None,
    include_expired: bool = False,
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
) -> SearchResponse:
    """Instant hybrid search (<50ms without LLM) with SQL-first ACL and contract expiry filters."""
    result = await hybrid_search_documents(
        db,
        property_id=ctx.property_id,
        user_role=ctx.role,
        query=q.strip(),
        embedder=embedder,
        category=category,
        include_expired=include_expired,
        limit=limit,
    )
    hits = [
        SearchHitResponse(
            chunk_id=h.chunk_id,
            document_id=h.document_id,
            document_title=h.document_title,
            filename=h.filename,
            category=h.category,
            partner_name=h.partner_name,
            valid_to=h.valid_to,
            is_expired=h.is_expired,
            page_number=h.page_number,
            excerpt=h.excerpt,
            score=h.score,
            semantic_score=h.semantic_score,
            lexical_score=h.lexical_score,
        )
        for h in result.hits
    ]
    return SearchResponse(
        query=result.query,
        results=hits,
        total=len(hits),
        latency_ms=result.latency_ms,
    )
