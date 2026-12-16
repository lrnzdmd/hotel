import os
from collections.abc import AsyncIterator, Callable, Coroutine
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings
from app.core.database import Base, get_db
from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.core.security import hash_password
from app.main import create_app
from app.models.enums import Role
from app.models.property import Membership, Property
from app.models.user import User
from app.services.embeddings import DeterministicHashEmbeddingClient, get_embedding_client
from app.services.indexing import get_job_enqueuer, index_document
from app.services.storage import LocalFileStorage


def _test_database_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", "sqlite+aiosqlite:///:memory:")


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        app_env="test",
        database_url=_test_database_url(),
        session_secret="test-session-secret-at-least-32-chars-long",
        login_rate_limit_max_attempts=5,
        login_ip_rate_limit_max_attempts=20,
        login_rate_limit_window_seconds=60,
        upload_dir=str(tmp_path / "uploads"),
        max_upload_mb=2,
    )


@pytest.fixture
async def db_engine(test_settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(test_settings.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    factory = async_sessionmaker(bind=db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest.fixture
def rate_limiter() -> InMemoryRateLimiter:
    return InMemoryRateLimiter()


class InlineJobEnqueuer:
    """Runs document indexing immediately in-process during integration tests."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embedder: DeterministicHashEmbeddingClient,
        storage: LocalFileStorage,
    ) -> None:
        self._session_factory = session_factory
        self._embedder = embedder
        self._storage = storage
        self.enqueued_ids: list[UUID] = []

    async def enqueue_document_indexing(self, document_id: UUID) -> None:
        self.enqueued_ids.append(document_id)
        async with self._session_factory() as session:
            await index_document(
                session,
                document_id=document_id,
                embedder=self._embedder,
                storage=self._storage,
            )


@pytest.fixture
async def app(
    db_engine: AsyncEngine,
    test_settings: Settings,
    rate_limiter: InMemoryRateLimiter,
) -> AsyncIterator[Any]:
    factory = async_sessionmaker(bind=db_engine, class_=AsyncSession, expire_on_commit=False)
    embedder = DeterministicHashEmbeddingClient(dim=test_settings.embedding_dim)
    storage = LocalFileStorage(test_settings.upload_dir)
    enqueuer = InlineJobEnqueuer(factory, embedder, storage)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    fastapi_app = create_app()
    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_settings] = lambda: test_settings
    fastapi_app.dependency_overrides[get_rate_limiter] = lambda: rate_limiter
    fastapi_app.dependency_overrides[get_embedding_client] = lambda: embedder
    fastapi_app.dependency_overrides[get_job_enqueuer] = lambda: enqueuer
    yield fastapi_app
    fastapi_app.dependency_overrides.clear()


@pytest.fixture
async def client(app: Any) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client


@pytest.fixture
def make_client(app: Any) -> Callable[[], AsyncClient]:
    def _factory() -> AsyncClient:
        transport = ASGITransport(app=app)
        return AsyncClient(transport=transport, base_url="http://testserver")

    return _factory


async def create_user_with_membership(
    db: AsyncSession,
    *,
    email: str,
    full_name: str,
    password: str = "HotelSecurePass123!",
    is_active: bool = True,
    memberships: list[tuple[Property, Role, str]] | None = None,
) -> User:
    user = User(
        email=email.lower(),
        full_name=full_name,
        password_hash=hash_password(password),
        is_active=is_active,
    )
    db.add(user)
    await db.flush()
    for prop, role, department in memberships or []:
        db.add(
            Membership(
                user_id=user.id,
                property_id=prop.id,
                role=role.value,
                department=department,
            )
        )
    await db.commit()
    await db.refresh(user)
    return user


async def login_client(
    client: AsyncClient,
    *,
    email: str,
    password: str = "HotelSecurePass123!",
) -> str:
    """Fetch CSRF token, log in, and return the rotated session CSRF token."""
    csrf_resp = await client.get("/api/auth/csrf")
    assert csrf_resp.status_code == 200
    pre_csrf = csrf_resp.json()["csrf_token"]

    login_resp = await client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": pre_csrf},
    )
    assert login_resp.status_code == 200, login_resp.text
    csrf_token: str = login_resp.json()["csrf_token"]
    return csrf_token


type LoginHelper = Callable[..., Coroutine[Any, Any, str]]
