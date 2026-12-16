from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services.pms.base import (
    PMSAdapter,
    PMSConflictError,
    PMSError,
    PMSNotFoundError,
    PMSUpgradeApprovalRequiredError,
    ReservationDTO,
    RoomDTO,
    RoomMoveResult,
    TicketDTO,
)
from app.services.pms.mini_pms import MiniPMSAdapter


def get_pms_adapter(db: Annotated[AsyncSession, Depends(get_db)]) -> PMSAdapter:
    """FastAPI dependency returning the active PMSAdapter (Mini-PMS by default)."""
    return MiniPMSAdapter(db)


__all__ = [
    "MiniPMSAdapter",
    "PMSAdapter",
    "PMSConflictError",
    "PMSError",
    "PMSNotFoundError",
    "PMSUpgradeApprovalRequiredError",
    "ReservationDTO",
    "RoomDTO",
    "RoomMoveResult",
    "TicketDTO",
    "get_pms_adapter",
]
