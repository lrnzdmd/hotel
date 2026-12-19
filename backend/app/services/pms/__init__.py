from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services.pms.base import (
    AmountByCategoryDTO,
    AuditFolioLineDTO,
    CardBrandBreakdownDTO,
    ChannelRevenueDTO,
    CityTaxSuggestionDTO,
    DailyOccupancyDTO,
    FolioTransactionDTO,
    FrontDeskTodayDTO,
    GuestRegistrationData,
    GuestRegistrationDTO,
    NightAuditCloseResult,
    NightAuditDTO,
    OccupancyCalendarDTO,
    PaymentMethodBreakdownDTO,
    PMSAdapter,
    PMSConflictError,
    PMSError,
    PMSNotFoundError,
    PMSUpgradeApprovalRequiredError,
    RecentPaymentDTO,
    ReservationDTO,
    ReservationFolioDTO,
    RevenueSummaryDTO,
    RoomDTO,
    RoomMoveResult,
    TicketDTO,
)
from app.services.pms.mini_pms import MiniPMSAdapter


def get_pms_adapter(db: Annotated[AsyncSession, Depends(get_db)]) -> PMSAdapter:
    """FastAPI dependency returning the active PMSAdapter (Mini-PMS by default)."""
    return MiniPMSAdapter(db)


__all__ = [
    "AmountByCategoryDTO",
    "AuditFolioLineDTO",
    "CardBrandBreakdownDTO",
    "ChannelRevenueDTO",
    "CityTaxSuggestionDTO",
    "DailyOccupancyDTO",
    "FolioTransactionDTO",
    "FrontDeskTodayDTO",
    "GuestRegistrationDTO",
    "GuestRegistrationData",
    "MiniPMSAdapter",
    "NightAuditCloseResult",
    "NightAuditDTO",
    "OccupancyCalendarDTO",
    "PMSAdapter",
    "PMSConflictError",
    "PMSError",
    "PMSNotFoundError",
    "PMSUpgradeApprovalRequiredError",
    "PaymentMethodBreakdownDTO",
    "RecentPaymentDTO",
    "ReservationDTO",
    "ReservationFolioDTO",
    "RevenueSummaryDTO",
    "RoomDTO",
    "RoomMoveResult",
    "TicketDTO",
    "get_pms_adapter",
]
