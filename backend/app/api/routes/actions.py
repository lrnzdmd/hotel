from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PropertyContext, get_property_context
from app.core.database import get_db
from app.models.copilot import ActionProposal, AuditEvent
from app.models.enums import (
    ActionProposalStatus,
    ActionType,
    Role,
    TicketDepartment,
    TicketPriority,
)
from app.models.user import utcnow
from app.schemas.copilot import ActionProposalResponse
from app.services.pms import (
    PMSAdapter,
    PMSConflictError,
    PMSNotFoundError,
    PMSUpgradeApprovalRequiredError,
    get_pms_adapter,
)

router = APIRouter(prefix="/properties/{property_id}/actions", tags=["actions"])


def _to_action_response(p: ActionProposal) -> ActionProposalResponse:
    return ActionProposalResponse(
        id=p.id,
        property_id=p.property_id,
        message_id=p.message_id,
        proposed_by=p.proposed_by,
        action_type=ActionType(p.action_type),
        payload=p.payload,
        summary_text=p.summary_text,
        requires_manager_approval=p.requires_manager_approval,
        status=ActionProposalStatus(p.status),
        idempotency_key=p.idempotency_key,
        confirmed_by=p.confirmed_by,
        confirmed_at=p.confirmed_at,
        result=p.result,
        created_at=p.created_at,
    )


async def _load_proposal_for_update(
    db: AsyncSession,
    *,
    property_id: UUID,
    action_id: UUID,
) -> ActionProposal:
    stmt = select(ActionProposal).where(
        ActionProposal.id == action_id,
        ActionProposal.property_id == property_id,
    )
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    proposal = (await db.execute(stmt)).scalar_one_or_none()
    if proposal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action proposal not found",
        )
    return proposal


@router.get("/", response_model=list[ActionProposalResponse], operation_id="listActionProposals")
async def list_action_proposals(
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    proposal_status: Annotated[ActionProposalStatus | None, Query(alias="status")] = None,
    pending_approval_only: bool = False,
) -> list[ActionProposalResponse]:
    """List action proposals (managers see all property proposals; staff see their own)."""
    stmt = select(ActionProposal).where(ActionProposal.property_id == ctx.property_id)

    if ctx.role != Role.MANAGER:
        stmt = stmt.where(ActionProposal.proposed_by == ctx.user.id)

    if proposal_status is not None:
        stmt = stmt.where(ActionProposal.status == proposal_status.value)

    if pending_approval_only:
        stmt = stmt.where(
            ActionProposal.requires_manager_approval.is_(True),
            ActionProposal.status == ActionProposalStatus.PENDING_APPROVAL.value,
        )

    stmt = stmt.order_by(ActionProposal.created_at.desc()).limit(100)
    rows = (await db.execute(stmt)).scalars().all()
    return [_to_action_response(p) for p in rows]


@router.post(
    "/{action_id}/confirm",
    response_model=ActionProposalResponse,
    operation_id="confirmActionProposal",
)
async def confirm_action_proposal(
    action_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    pms: Annotated[PMSAdapter, Depends(get_pms_adapter)],
) -> ActionProposalResponse:
    """Confirm and atomically execute a Human-in-the-Loop ActionProposal on the PMSAdapter."""
    proposal = await _load_proposal_for_update(
        db,
        property_id=ctx.property_id,
        action_id=action_id,
    )

    # Idempotent replay: clicking Confirm twice never duplicates PMS mutations or tickets.
    if proposal.status == ActionProposalStatus.EXECUTED.value:
        return _to_action_response(proposal)

    if proposal.status in (
        ActionProposalStatus.REJECTED.value,
        ActionProposalStatus.EXPIRED.value,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot confirm proposal in status '{proposal.status}'",
        )

    # Server-side RBAC re-validation.
    if proposal.requires_manager_approval and ctx.role != Role.MANAGER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Questa azione richiede l'approvazione della Direzione (Manager).",
        )

    if (
        not proposal.requires_manager_approval
        and proposal.proposed_by != ctx.user.id
        and ctx.role != Role.MANAGER
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo chi ha proposto l'azione o un Manager può confermarla.",
        )

    execution_result: dict[str, Any]
    try:
        if proposal.action_type in (
            ActionType.MOVE_GUEST_ROOM.value,
            ActionType.REQUEST_UPGRADE_APPROVAL.value,
        ):
            move = await pms.move_guest_room(
                ctx.property_id,
                reservation_id=UUID(str(proposal.payload["reservation_id"])),
                target_room_number=str(proposal.payload["target_room"]),
                reason=str(proposal.payload.get("reason") or "Cambio camera da Desk Copilot"),
                actor_user_id=ctx.user.id,
                allow_upgrade=proposal.requires_manager_approval and ctx.role == Role.MANAGER,
                auto_commit=False,
            )
            execution_result = {
                "reservation_id": str(move.reservation.id),
                "guest_name": move.reservation.guest_name,
                "from_room": move.from_room_number,
                "to_room": move.to_room_number,
                "is_upgrade": move.is_upgrade,
                "housekeeping_ticket_id": (
                    str(move.housekeeping_ticket.id) if move.housekeeping_ticket else None
                ),
            }
        elif proposal.action_type == ActionType.CREATE_TICKET.value:
            ticket = await pms.create_service_ticket(
                ctx.property_id,
                room_number=str(proposal.payload["room_number"]),
                department=TicketDepartment(str(proposal.payload["department"])),
                summary=str(proposal.payload["summary"]),
                priority=TicketPriority(
                    str(proposal.payload.get("priority", TicketPriority.NORMAL.value))
                ),
                created_by=ctx.user.id,
                auto_commit=False,
            )
            execution_result = {
                "ticket_id": str(ticket.id),
                "room_number": ticket.room_number,
                "department": ticket.department.value,
                "priority": ticket.priority.value,
                "status": ticket.status.value,
            }
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported action type: {proposal.action_type}",
            )
    except PMSNotFoundError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PMSUpgradeApprovalRequiredError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except PMSConflictError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    proposal.status = ActionProposalStatus.EXECUTED.value
    proposal.confirmed_by = ctx.user.id
    proposal.confirmed_at = utcnow()
    proposal.result = execution_result

    db.add(
        AuditEvent(
            property_id=ctx.property_id,
            actor_id=ctx.user.id,
            event_type=f"action.{proposal.action_type}.confirmed",
            target_type="action_proposal",
            target_id=str(proposal.id),
            event_metadata={
                "summary": proposal.summary_text,
                "requires_manager_approval": proposal.requires_manager_approval,
                "result": execution_result,
            },
        )
    )

    await db.commit()
    await db.refresh(proposal)
    return _to_action_response(proposal)


@router.post(
    "/{action_id}/reject",
    response_model=ActionProposalResponse,
    operation_id="rejectActionProposal",
)
async def reject_action_proposal(
    action_id: UUID,
    ctx: Annotated[PropertyContext, Depends(get_property_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ActionProposalResponse:
    """Reject/cancel a pending ActionProposal and record an AuditEvent."""
    proposal = await _load_proposal_for_update(
        db,
        property_id=ctx.property_id,
        action_id=action_id,
    )

    if proposal.status == ActionProposalStatus.REJECTED.value:
        return _to_action_response(proposal)

    if proposal.status == ActionProposalStatus.EXECUTED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot reject an action that has already been executed",
        )

    if proposal.proposed_by != ctx.user.id and ctx.role != Role.MANAGER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo chi ha proposto l'azione o un Manager può rifiutarla.",
        )

    proposal.status = ActionProposalStatus.REJECTED.value
    proposal.confirmed_by = ctx.user.id
    proposal.confirmed_at = utcnow()

    db.add(
        AuditEvent(
            property_id=ctx.property_id,
            actor_id=ctx.user.id,
            event_type=f"action.{proposal.action_type}.rejected",
            target_type="action_proposal",
            target_id=str(proposal.id),
            event_metadata={"summary": proposal.summary_text},
        )
    )

    await db.commit()
    await db.refresh(proposal)
    return _to_action_response(proposal)
