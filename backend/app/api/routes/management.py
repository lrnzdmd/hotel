from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import PropertyContext, require_property_role
from app.core.database import get_db
from app.models.copilot import AuditEvent
from app.models.enums import Role
from app.schemas.management import (
    AnalyticsOverviewResponse,
    AuditEventItem,
    AuditLogResponse,
)
from app.services.analytics import get_property_analytics_overview

router = APIRouter(prefix="/properties/{property_id}", tags=["management"])


@router.get(
    "/analytics/overview/",
    response_model=AnalyticsOverviewResponse,
    operation_id="getAnalyticsOverview",
)
async def get_analytics_overview(
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.MANAGER))],
    db: Annotated[AsyncSession, Depends(get_db)],
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> AnalyticsOverviewResponse:
    """Return aggregated operational & training insights (Art. 4 / GDPR compliant)."""
    return await get_property_analytics_overview(
        db,
        hotel_property=ctx.hotel_property,
        days=days,
    )


@router.get(
    "/audit/",
    response_model=AuditLogResponse,
    operation_id="listAuditEvents",
)
async def list_audit_events(
    ctx: Annotated[PropertyContext, Depends(require_property_role(Role.MANAGER))],
    db: Annotated[AsyncSession, Depends(get_db)],
    event_type: Annotated[str | None, Query(max_length=80)] = None,
    target_type: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditLogResponse:
    """Paginated security audit log (manager-only; cross-property -> 404)."""
    filters = [AuditEvent.property_id == ctx.property_id]
    if event_type and event_type.strip():
        filters.append(AuditEvent.event_type == event_type.strip())
    if target_type and target_type.strip():
        filters.append(AuditEvent.target_type == target_type.strip())

    total = int((await db.execute(select(func.count(AuditEvent.id)).where(*filters))).scalar_one())

    stmt = (
        select(AuditEvent)
        .options(selectinload(AuditEvent.actor))
        .where(*filters)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    events = (await db.execute(stmt)).scalars().all()

    return AuditLogResponse(
        items=[
            AuditEventItem(
                id=ev.id,
                event_type=ev.event_type,
                target_type=ev.target_type,
                target_id=ev.target_id,
                actor_email=ev.actor.email if ev.actor else None,
                actor_name=ev.actor.full_name if ev.actor else None,
                metadata=ev.event_metadata,
                created_at=ev.created_at,
            )
            for ev in events
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
