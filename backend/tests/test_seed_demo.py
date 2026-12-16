from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.enums import DocumentStatus
from app.models.pms import Reservation, Room
from app.models.property import Property
from app.models.user import User
from app.scripts.seed_demo import seed_demo_data
from app.services.embeddings import DeterministicHashEmbeddingClient
from app.services.storage import LocalFileStorage


async def test_seed_demo_data_is_idempotent(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    storage = LocalFileStorage(tmp_path / "uploads")
    embedder = DeterministicHashEmbeddingClient(dim=1024)

    first = await seed_demo_data(db_session, storage=storage, embedder=embedder)
    assert first == {"properties": 2, "users": 4, "rooms": 20, "documents": 7}

    # Re-running seed_demo_data must NOT duplicate rows or documents.
    second = await seed_demo_data(db_session, storage=storage, embedder=embedder)
    assert second == {"properties": 2, "users": 4, "rooms": 20, "documents": 7}

    prop_count = int((await db_session.execute(select(func.count(Property.id)))).scalar_one())
    user_count = int((await db_session.execute(select(func.count(User.id)))).scalar_one())
    room_count = int((await db_session.execute(select(func.count(Room.id)))).scalar_one())
    doc_count = int((await db_session.execute(select(func.count(Document.id)))).scalar_one())

    assert prop_count == 2
    assert user_count == 4
    assert room_count == 20
    assert doc_count == 7

    sop_doc = (
        await db_session.execute(
            select(Document).where(Document.filename == "SOP_FrontDesk_Aurora.pdf")
        )
    ).scalar_one()
    assert sop_doc.status == DocumentStatus.READY.value
    assert sop_doc.page_count == 3

    mario = (
        await db_session.execute(select(Reservation).where(Reservation.guest_name == "Mario Rossi"))
    ).scalar_one()
    room_203 = (await db_session.execute(select(Room).where(Room.id == mario.room_id))).scalar_one()
    assert room_203.number == "203"
