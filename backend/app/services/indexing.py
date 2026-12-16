from __future__ import annotations

from typing import Protocol
from uuid import UUID

from arq import create_pool
from arq.connections import RedisSettings
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.document import Document, DocumentChunk
from app.models.enums import DocumentStatus
from app.services.embeddings import EmbeddingClient
from app.services.extraction import chunk_pages, extract_pages
from app.services.storage import LocalFileStorage

EMBED_BATCH_SIZE = 16


class JobEnqueuer(Protocol):
    async def enqueue_document_indexing(self, document_id: UUID) -> None:
        """Schedule asynchronous indexing for `document_id`."""
        ...


class ArqJobEnqueuer:
    def __init__(self, redis_url: str) -> None:
        self._redis_settings = RedisSettings.from_dsn(redis_url)

    async def enqueue_document_indexing(self, document_id: UUID) -> None:
        pool = await create_pool(self._redis_settings)
        try:
            await pool.enqueue_job("index_document_job", str(document_id))
        finally:
            await pool.aclose()


def get_job_enqueuer() -> JobEnqueuer:
    return ArqJobEnqueuer(get_settings().redis_url)


async def index_document(
    db: AsyncSession,
    *,
    document_id: UUID,
    embedder: EmbeddingClient,
    storage: LocalFileStorage,
) -> Document:
    """Extract pages, chunk text, generate local embeddings, and persist searchable chunks."""
    result = await db.execute(select(Document).where(Document.id == document_id))
    document = result.scalar_one_or_none()
    if document is None:
        raise ValueError(f"Document {document_id} not found")

    document.status = DocumentStatus.INDEXING.value
    document.error_message = None
    await db.commit()

    try:
        raw_bytes = storage.read_bytes(document.storage_path)
        pages = extract_pages(
            raw_bytes,
            content_type=document.content_type,
            filename=document.filename,
        )
        chunks = chunk_pages(pages)
        if not chunks:
            raise ValueError("No extractable text found in document")

        embeddings: list[list[float]] = []
        for i in range(0, len(chunks), EMBED_BATCH_SIZE):
            batch_texts = [c.content for c in chunks[i : i + EMBED_BATCH_SIZE]]
            batch_vectors = await embedder.embed_texts(batch_texts)
            embeddings.extend(batch_vectors)

        # Idempotent re-indexing: replace any previous chunks for this document.
        await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))

        bind = db.get_bind()
        is_postgres = bind is not None and bind.dialect.name == "postgresql"

        chunk_models: list[DocumentChunk] = []
        for chunk, vector in zip(chunks, embeddings, strict=True):
            chunk_models.append(
                DocumentChunk(
                    document_id=document.id,
                    property_id=document.property_id,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    token_count=chunk.token_count,
                    embedding=vector,
                    search_tsv=None if is_postgres else chunk.content.lower(),
                )
            )
        db.add_all(chunk_models)
        await db.flush()

        if is_postgres:
            # Combine Italian stemming + simple dictionary (preserves codes & partner names).
            await db.execute(
                update(DocumentChunk)
                .where(DocumentChunk.document_id == document.id)
                .values(
                    search_tsv=func.to_tsvector("italian", DocumentChunk.content).op("||")(
                        func.to_tsvector("simple", DocumentChunk.content)
                    )
                )
            )

        document.page_count = len(pages)
        document.status = DocumentStatus.READY.value
        document.error_message = None
        await db.commit()
        await db.refresh(document)
        return document
    except Exception as exc:
        await db.rollback()
        err_result = await db.execute(select(Document).where(Document.id == document_id))
        failed_doc = err_result.scalar_one_or_none()
        if failed_doc is not None:
            failed_doc.status = DocumentStatus.FAILED.value
            failed_doc.error_message = str(exc)[:500]
            await db.commit()
            await db.refresh(failed_doc)
            return failed_doc
        raise
