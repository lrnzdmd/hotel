from typing import Any
from uuid import UUID

from arq import cron
from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.database import async_session_factory
from app.services.embeddings import get_embedding_client
from app.services.indexing import index_document
from app.services.pms.guest_registry import purge_expired_guest_registrations
from app.services.storage import LocalFileStorage


async def ping_job(_ctx: dict[str, Any]) -> str:
    """Smoke-test background job for the ARQ worker."""
    return "pong"


async def index_document_job(_ctx: dict[str, Any], document_id: str) -> str:
    """Background ARQ job that extracts, chunks, embeds, and indexes an uploaded document."""
    settings = get_settings()
    storage = LocalFileStorage(settings.upload_dir)
    embedder = get_embedding_client()
    async with async_session_factory() as db:
        doc = await index_document(
            db,
            document_id=UUID(document_id),
            embedder=embedder,
            storage=storage,
        )
        return doc.status


async def purge_guest_registrations_job(_ctx: dict[str, Any]) -> int:
    """Nightly GDPR purge of guest identity data past its retention period."""
    async with async_session_factory() as db:
        return await purge_expired_guest_registrations(db)


class WorkerSettings:
    """ARQ worker configuration for async document chunking & embedding jobs."""

    functions = [ping_job, index_document_job, purge_guest_registrations_job]
    cron_jobs = [
        cron("app.worker.purge_guest_registrations_job", hour={3}, minute={15}, run_at_startup=True)
    ]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
