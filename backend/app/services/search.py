from __future__ import annotations

import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document, DocumentChunk
from app.models.enums import DocumentCategory, DocumentStatus, Role, allowed_min_roles
from app.services.embeddings import EmbeddingClient

logger = logging.getLogger(__name__)

RRF_K = 60.0
MIN_SEMANTIC_SIMILARITY = 0.15


@dataclass(frozen=True, slots=True)
class HybridSearchHit:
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


@dataclass(frozen=True, slots=True)
class HybridSearchResult:
    query: str
    hits: list[HybridSearchHit]
    latency_ms: int


def _format_pgvector(vec: list[float]) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in vec) + "]"


def _build_excerpt(content: str, query: str, max_len: int = 340) -> str:
    compact = re.sub(r"\s+", " ", content).strip()
    if len(compact) <= max_len:
        return compact

    terms = [t for t in re.findall(r"[a-z0-9àèéìòù]{3,}", query.lower())]
    lower = compact.lower()
    match_pos = -1
    for term in terms:
        pos = lower.find(term)
        if pos != -1:
            match_pos = pos
            break

    if match_pos <= max_len // 3:
        return compact[: max_len - 1].rstrip() + "…"

    start = max(0, match_pos - max_len // 3)
    end = min(len(compact), start + max_len)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(compact) else ""
    return f"{prefix}{compact[start:end].strip()}{suffix}"


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _lexical_overlap_score(content: str, query: str) -> float:
    q_tokens = re.findall(r"[a-z0-9àèéìòù]+", query.lower())
    if not q_tokens:
        return 0.0
    lower = content.lower()
    c_tokens = set(re.findall(r"[a-z0-9àèéìòù]+", lower))
    matched = sum(1 for t in q_tokens if t in c_tokens or (len(t) >= 3 and t in lower))
    if matched == 0:
        return 0.0
    phrase_bonus = 0.35 if query.strip().lower() in lower else 0.0
    return (matched / len(q_tokens)) + phrase_bonus


async def hybrid_search_documents(
    db: AsyncSession,
    *,
    property_id: UUID,
    user_role: Role,
    query: str,
    embedder: EmbeddingClient,
    category: DocumentCategory | None = None,
    include_expired: bool = False,
    limit: int = 8,
    today: date | None = None,
) -> HybridSearchResult:
    """Execute SQL-first ACL-filtered hybrid search (pgvector cosine + tsvector FTS + RRF)."""
    started = time.perf_counter()
    as_of = today or date.today()
    allowed_roles = [r.value for r in allowed_min_roles(user_role)]

    query_embedding: list[float] | None = None
    try:
        vectors = await embedder.embed_texts([query])
        if vectors:
            query_embedding = vectors[0]
    except Exception:
        logger.warning("Local embedder unavailable during search; falling back to lexical search")

    bind = db.get_bind()
    is_postgres = bind is not None and bind.dialect.name == "postgresql"

    if is_postgres:
        hits = await _search_postgres(
            db,
            property_id=property_id,
            allowed_roles=allowed_roles,
            query=query,
            query_embedding=query_embedding,
            category=category,
            include_expired=include_expired,
            limit=limit,
            today=as_of,
        )
    else:
        hits = await _search_portable(
            db,
            property_id=property_id,
            allowed_roles=allowed_roles,
            query=query,
            query_embedding=query_embedding,
            category=category,
            include_expired=include_expired,
            limit=limit,
            today=as_of,
        )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return HybridSearchResult(query=query, hits=hits, latency_ms=elapsed_ms)


_PG_HYBRID_RRF_SQL = text(
    """
    WITH acl_chunks AS (
        SELECT
            c.id AS chunk_id,
            c.document_id,
            c.page_number,
            c.content,
            c.embedding,
            c.search_tsv,
            d.title AS document_title,
            d.filename,
            d.category,
            d.partner_name,
            d.valid_to
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.property_id = :property_id
          AND d.property_id = :property_id
          AND d.status = 'ready'
          AND d.archived_at IS NULL
          AND d.min_role IN :allowed_roles
          AND (CAST(:category AS varchar) IS NULL OR d.category = CAST(:category AS varchar))
          AND (
              CAST(:include_expired AS boolean) = TRUE
              OR d.valid_to IS NULL
              OR d.valid_to >= :today
          )
    ),
    semantic AS (
        SELECT
            chunk_id,
            (1.0 - (embedding <=> CAST(:query_embedding AS vector))) AS semantic_score,
            ROW_NUMBER() OVER (
                ORDER BY embedding <=> CAST(:query_embedding AS vector) ASC
            ) AS sem_rank
        FROM acl_chunks
        WHERE embedding IS NOT NULL
          AND (1.0 - (embedding <=> CAST(:query_embedding AS vector))) >= :min_semantic_score
        ORDER BY embedding <=> CAST(:query_embedding AS vector) ASC
        LIMIT :candidate_limit
    ),
    lexical AS (
        SELECT
            chunk_id,
            ts_rank_cd(
                search_tsv,
                websearch_to_tsquery('italian', :query)
                    || websearch_to_tsquery('simple', :query)
            ) AS lexical_score,
            ROW_NUMBER() OVER (
                ORDER BY ts_rank_cd(
                    search_tsv,
                    websearch_to_tsquery('italian', :query)
                        || websearch_to_tsquery('simple', :query)
                ) DESC
            ) AS lex_rank
        FROM acl_chunks
        WHERE search_tsv @@ (
            websearch_to_tsquery('italian', :query)
                || websearch_to_tsquery('simple', :query)
        )
        ORDER BY lexical_score DESC
        LIMIT :candidate_limit
    ),
    fused AS (
        SELECT
            COALESCE(s.chunk_id, l.chunk_id) AS chunk_id,
            COALESCE(1.0 / (60.0 + s.sem_rank), 0.0)
                + COALESCE(1.0 / (60.0 + l.lex_rank), 0.0) AS rrf_score,
            COALESCE(s.semantic_score, 0.0) AS semantic_score,
            COALESCE(l.lexical_score, 0.0) AS lexical_score
        FROM semantic s
        FULL OUTER JOIN lexical l ON s.chunk_id = l.chunk_id
    )
    SELECT
        a.chunk_id,
        a.document_id,
        a.document_title,
        a.filename,
        a.category,
        a.partner_name,
        a.valid_to,
        a.page_number,
        a.content,
        f.rrf_score,
        f.semantic_score,
        f.lexical_score
    FROM fused f
    JOIN acl_chunks a ON a.chunk_id = f.chunk_id
    ORDER BY f.rrf_score DESC, f.semantic_score DESC, f.lexical_score DESC
    LIMIT :limit
    """
).bindparams(bindparam("allowed_roles", expanding=True))

_PG_LEXICAL_ONLY_SQL = text(
    """
    WITH acl_chunks AS (
        SELECT
            c.id AS chunk_id,
            c.document_id,
            c.page_number,
            c.content,
            c.search_tsv,
            d.title AS document_title,
            d.filename,
            d.category,
            d.partner_name,
            d.valid_to
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.property_id = :property_id
          AND d.property_id = :property_id
          AND d.status = 'ready'
          AND d.archived_at IS NULL
          AND d.min_role IN :allowed_roles
          AND (CAST(:category AS varchar) IS NULL OR d.category = CAST(:category AS varchar))
          AND (
              CAST(:include_expired AS boolean) = TRUE
              OR d.valid_to IS NULL
              OR d.valid_to >= :today
          )
    ),
    lexical AS (
        SELECT
            chunk_id,
            ts_rank_cd(
                search_tsv,
                websearch_to_tsquery('italian', :query)
                    || websearch_to_tsquery('simple', :query)
            ) AS lexical_score,
            ROW_NUMBER() OVER (
                ORDER BY ts_rank_cd(
                    search_tsv,
                    websearch_to_tsquery('italian', :query)
                        || websearch_to_tsquery('simple', :query)
                ) DESC
            ) AS lex_rank
        FROM acl_chunks
        WHERE search_tsv @@ (
            websearch_to_tsquery('italian', :query)
                || websearch_to_tsquery('simple', :query)
        )
        ORDER BY lexical_score DESC
        LIMIT :candidate_limit
    )
    SELECT
        a.chunk_id,
        a.document_id,
        a.document_title,
        a.filename,
        a.category,
        a.partner_name,
        a.valid_to,
        a.page_number,
        a.content,
        (1.0 / (60.0 + l.lex_rank)) AS rrf_score,
        0.0::double precision AS semantic_score,
        l.lexical_score
    FROM lexical l
    JOIN acl_chunks a ON a.chunk_id = l.chunk_id
    ORDER BY l.lexical_score DESC
    LIMIT :limit
    """
).bindparams(bindparam("allowed_roles", expanding=True))


async def _search_postgres(
    db: AsyncSession,
    *,
    property_id: UUID,
    allowed_roles: list[str],
    query: str,
    query_embedding: list[float] | None,
    category: DocumentCategory | None,
    include_expired: bool,
    limit: int,
    today: date,
) -> list[HybridSearchHit]:
    """Single-query PostgreSQL SQL-first ACL + pgvector HNSW + tsvector GIN + RRF."""
    params: dict[str, Any] = {
        "property_id": property_id,
        "allowed_roles": allowed_roles,
        "category": category.value if category is not None else None,
        "include_expired": include_expired,
        "today": today,
        "query": query,
        "candidate_limit": max(limit * 5, 30),
        "limit": limit,
    }

    if query_embedding is not None:
        params["query_embedding"] = _format_pgvector(query_embedding)
        params["min_semantic_score"] = MIN_SEMANTIC_SIMILARITY
        sql = _PG_HYBRID_RRF_SQL
    else:
        sql = _PG_LEXICAL_ONLY_SQL

    rows = (await db.execute(sql, params)).mappings().all()
    return [
        HybridSearchHit(
            chunk_id=row["chunk_id"],
            document_id=row["document_id"],
            document_title=row["document_title"],
            filename=row["filename"],
            category=DocumentCategory(row["category"]),
            partner_name=row["partner_name"],
            valid_to=row["valid_to"],
            is_expired=row["valid_to"] is not None and row["valid_to"] < today,
            page_number=int(row["page_number"]),
            excerpt=_build_excerpt(str(row["content"]), query),
            score=round(float(row["rrf_score"]), 6),
            semantic_score=round(float(row["semantic_score"]), 4),
            lexical_score=round(float(row["lexical_score"]), 4),
        )
        for row in rows
    ]


async def _search_portable(
    db: AsyncSession,
    *,
    property_id: UUID,
    allowed_roles: list[str],
    query: str,
    query_embedding: list[float] | None,
    category: DocumentCategory | None,
    include_expired: bool,
    limit: int,
    today: date,
) -> list[HybridSearchHit]:
    """SQL-first ACL filter + RRF fallback for SQLite unit tests."""
    stmt = (
        select(DocumentChunk, Document)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.property_id == property_id,
            Document.property_id == property_id,
            Document.status == DocumentStatus.READY.value,
            Document.archived_at.is_(None),
            Document.min_role.in_(allowed_roles),
        )
    )
    if category is not None:
        stmt = stmt.where(Document.category == category.value)
    if not include_expired:
        stmt = stmt.where(or_(Document.valid_to.is_(None), Document.valid_to >= today))

    rows = (await db.execute(stmt)).all()
    if not rows:
        return []

    sem_scored: list[tuple[UUID, float]] = []
    lex_scored: list[tuple[UUID, float]] = []
    by_chunk_id: dict[UUID, tuple[DocumentChunk, Document]] = {}

    for chunk, doc in rows:
        by_chunk_id[chunk.id] = (chunk, doc)
        if query_embedding is not None and chunk.embedding:
            sim = _cosine_similarity(query_embedding, chunk.embedding)
            if sim >= MIN_SEMANTIC_SIMILARITY:
                sem_scored.append((chunk.id, sim))
        lex = _lexical_overlap_score(chunk.content, query)
        if lex > 0.0:
            lex_scored.append((chunk.id, lex))

    sem_scored.sort(key=lambda item: item[1], reverse=True)
    lex_scored.sort(key=lambda item: item[1], reverse=True)

    sem_ranks = {cid: (rank, score) for rank, (cid, score) in enumerate(sem_scored, start=1)}
    lex_ranks = {cid: (rank, score) for rank, (cid, score) in enumerate(lex_scored, start=1)}

    candidate_ids = set(sem_ranks.keys()) | set(lex_ranks.keys())
    fused: list[tuple[UUID, float, float, float]] = []
    for cid in candidate_ids:
        rrf = 0.0
        sem_score = 0.0
        lex_score = 0.0
        if cid in sem_ranks:
            rank, sem_score = sem_ranks[cid]
            rrf += 1.0 / (RRF_K + rank)
        if cid in lex_ranks:
            rank, lex_score = lex_ranks[cid]
            rrf += 1.0 / (RRF_K + rank)
        fused.append((cid, rrf, sem_score, lex_score))

    fused.sort(key=lambda item: (item[1], item[2], item[3]), reverse=True)

    hits: list[HybridSearchHit] = []
    for cid, rrf, sem_score, lex_score in fused[:limit]:
        chunk, doc = by_chunk_id[cid]
        hits.append(
            HybridSearchHit(
                chunk_id=chunk.id,
                document_id=doc.id,
                document_title=doc.title,
                filename=doc.filename,
                category=DocumentCategory(doc.category),
                partner_name=doc.partner_name,
                valid_to=doc.valid_to,
                is_expired=doc.valid_to is not None and doc.valid_to < today,
                page_number=chunk.page_number,
                excerpt=_build_excerpt(chunk.content, query),
                score=round(rrf, 6),
                semantic_score=round(sem_score, 4),
                lexical_score=round(lex_score, 4),
            )
        )
    return hits
