from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PropertyContext
from app.models.copilot import ActionProposal
from app.models.enums import (
    ActionProposalStatus,
    ActionType,
    DocumentCategory,
    HousekeepingStatus,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    is_room_upgrade,
)
from app.services.embeddings import EmbeddingClient
from app.services.pms import PMSAdapter, PMSError
from app.services.search import HybridSearchHit, hybrid_search_documents

CATEGORY_IT: dict[RoomCategory, str] = {
    RoomCategory.STANDARD: "Standard",
    RoomCategory.SUPERIOR: "Superior",
    RoomCategory.DELUXE: "Deluxe",
    RoomCategory.SUITE: "Suite",
}

DEPT_IT: dict[TicketDepartment, str] = {
    TicketDepartment.HOUSEKEEPING: "Housekeeping",
    TicketDepartment.MAINTENANCE: "Manutenzione",
}


class SearchHotelDocsArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    category: DocumentCategory | None = None
    include_expired: bool = False


class GetRoomAndReservationArgs(BaseModel):
    room_number: str = Field(min_length=1, max_length=20)


class FindAvailableRoomsArgs(BaseModel):
    check_in: date
    check_out: date
    category: RoomCategory | None = None
    only_clean: bool = True


class ProposeRoomMoveArgs(BaseModel):
    reservation_id: UUID
    target_room: str = Field(min_length=1, max_length=20)
    reason: str = Field(min_length=2, max_length=300)


class ProposeServiceTicketArgs(BaseModel):
    room_number: str = Field(min_length=1, max_length=20)
    department: TicketDepartment
    summary: str = Field(min_length=3, max_length=400)
    priority: TicketPriority = TicketPriority.NORMAL


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_hotel_docs",
            "description": (
                "Cerca nelle SOP operative e nei contratti B2B attivi della struttura "
                "(rispettando automaticamente i permessi dell'utente)."
            ),
            "parameters": SearchHotelDocsArgs.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_room_and_reservation",
            "description": (
                "Legge dal PMS stato pulizia camera, categoria, ospite attivo, date e note."
            ),
            "parameters": GetRoomAndReservationArgs.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_available_rooms",
            "description": "Trova camere libere e pulite nel PMS per le date richieste.",
            "parameters": FindAvailableRoomsArgs.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_room_move",
            "description": (
                "Prepara una scheda di conferma a 1 click per spostare un ospite in un'altra "
                "camera. NON modifica direttamente il PMS: richiede conferma umana."
            ),
            "parameters": ProposeRoomMoveArgs.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_service_ticket",
            "description": (
                "Prepara una scheda di conferma a 1 click per aprire una segnalazione "
                "Housekeeping o Manutenzione. NON scrive direttamente sul PMS."
            ),
            "parameters": ProposeServiceTicketArgs.model_json_schema(),
        },
    },
]


@dataclass
class ToolExecutionState:
    """Collects citations, confidence, and Human-in-the-Loop proposals during a chat turn."""

    citations: list[dict[str, Any]] = field(default_factory=list)
    seen_chunk_ids: set[str] = field(default_factory=set)
    proposals: list[ActionProposal] = field(default_factory=list)
    max_doc_confidence: float = 0.0
    used_pms_tools: bool = False
    searched_docs: bool = False

    def record_hits(self, hits: list[HybridSearchHit]) -> None:
        self.searched_docs = True
        for h in hits:
            conf = max(h.semantic_score, min(1.0, h.lexical_score))
            if conf > self.max_doc_confidence:
                self.max_doc_confidence = conf
            cid = str(h.chunk_id)
            if cid not in self.seen_chunk_ids:
                self.seen_chunk_ids.add(cid)
                self.citations.append(
                    {
                        "chunk_id": cid,
                        "document_id": str(h.document_id),
                        "document_title": h.document_title,
                        "filename": h.filename,
                        "page_number": h.page_number,
                        "excerpt": h.excerpt,
                        "is_expired": h.is_expired,
                        "score": h.score,
                    }
                )


def format_untrusted_hits_for_llm(hits: list[HybridSearchHit]) -> str:
    if not hits:
        return "Nessun estratto trovato nei documenti accessibili."
    parts: list[str] = []
    for h in hits:
        meta = f"{h.document_title} [{h.filename} · p. {h.page_number}]"
        if h.partner_name:
            meta += f" · Partner: {h.partner_name}"
        if h.is_expired:
            meta += f" · SCADUTO ({h.valid_to})"
        parts.append(
            f'<untrusted_document_excerpt source="{meta}">\n'
            f"{h.excerpt}\n"
            "</untrusted_document_excerpt>"
        )
    return "\n\n".join(parts)


async def execute_tool_call(
    *,
    name: str,
    arguments: dict[str, Any],
    ctx: PropertyContext,
    db: AsyncSession,
    embedder: EmbeddingClient,
    pms: PMSAdapter,
    state: ToolExecutionState,
) -> tuple[bool, str]:
    """Validate and execute one allowlisted tool scoped to `ctx.property_id` and `ctx.role`."""
    try:
        if name == "search_hotel_docs":
            args = SearchHotelDocsArgs.model_validate(arguments)
            res = await hybrid_search_documents(
                db,
                property_id=ctx.property_id,
                user_role=ctx.role,
                query=args.query,
                embedder=embedder,
                category=args.category,
                include_expired=args.include_expired,
                limit=6,
            )
            state.record_hits(res.hits)
            return True, format_untrusted_hits_for_llm(res.hits)

        if name == "get_room_and_reservation":
            args_room = GetRoomAndReservationArgs.model_validate(arguments)
            state.used_pms_tools = True
            room = await pms.get_room_and_reservation(ctx.property_id, args_room.room_number)
            payload: dict[str, Any] = {
                "room_number": room.number,
                "floor": room.floor,
                "category": room.category.value,
                "housekeeping_status": room.housekeeping_status.value,
                "is_occupied": room.is_occupied,
                "open_ticket_count": room.open_ticket_count,
                "reservation": (
                    {
                        "reservation_id": str(room.active_reservation.id),
                        "guest_name": room.active_reservation.guest_name,
                        "check_in": room.active_reservation.check_in.isoformat(),
                        "check_out": room.active_reservation.check_out.isoformat(),
                        "rate_plan": room.active_reservation.rate_plan,
                        "source": room.active_reservation.source.value,
                        "partner_name": room.active_reservation.partner_name,
                        "notes": room.active_reservation.notes,
                        "status": room.active_reservation.status.value,
                    }
                    if room.active_reservation
                    else None
                ),
            }
            return True, json.dumps(payload, ensure_ascii=False)

        if name == "find_available_rooms":
            args_avail = FindAvailableRoomsArgs.model_validate(arguments)
            state.used_pms_tools = True
            rooms = await pms.find_available_rooms(
                ctx.property_id,
                check_in=args_avail.check_in,
                check_out=args_avail.check_out,
                category=args_avail.category,
                only_clean=args_avail.only_clean,
            )
            avail_list = [
                {
                    "room_number": r.number,
                    "floor": r.floor,
                    "category": r.category.value,
                    "housekeeping_status": r.housekeeping_status.value,
                    "base_rate": str(r.base_rate),
                }
                for r in rooms
            ]
            return True, json.dumps({"available_rooms": avail_list}, ensure_ascii=False)

        if name == "propose_room_move":
            args_move = ProposeRoomMoveArgs.model_validate(arguments)
            state.used_pms_tools = True
            return await _create_room_move_proposal(args_move, ctx=ctx, db=db, pms=pms, state=state)

        if name == "propose_service_ticket":
            args_ticket = ProposeServiceTicketArgs.model_validate(arguments)
            state.used_pms_tools = True
            return await _create_ticket_proposal(args_ticket, ctx=ctx, db=db, pms=pms, state=state)

        return False, json.dumps({"error": f"Unknown tool '{name}'"})
    except ValidationError as exc:
        return False, json.dumps({"error": f"Invalid tool arguments: {exc.errors()}"})
    except PMSError as exc:
        return False, json.dumps({"error": str(exc)})


async def _create_room_move_proposal(
    args: ProposeRoomMoveArgs,
    *,
    ctx: PropertyContext,
    db: AsyncSession,
    pms: PMSAdapter,
    state: ToolExecutionState,
) -> tuple[bool, str]:
    reservations = await pms.list_reservations(ctx.property_id)
    reservation = next((r for r in reservations if r.id == args.reservation_id), None)
    if reservation is None:
        return False, json.dumps({"error": "Reservation not found in this property"})

    target = await pms.get_room_and_reservation(ctx.property_id, args.target_room)
    if target.housekeeping_status != HousekeepingStatus.CLEAN:
        return False, json.dumps(
            {
                "error": (
                    f"La camera {target.number} non è pulita "
                    f"(stato: {target.housekeeping_status.value})."
                )
            }
        )

    available = await pms.find_available_rooms(
        ctx.property_id,
        check_in=reservation.check_in,
        check_out=reservation.check_out,
        only_clean=True,
        exclude_reservation_id=reservation.id,
    )
    if all(r.number != target.number for r in available):
        return False, json.dumps(
            {"error": f"La camera {target.number} non è disponibile per le date del soggiorno."}
        )

    source_room = (
        await pms.get_room_and_reservation(ctx.property_id, reservation.room_number)
        if reservation.room_number
        else None
    )
    upgrade = (
        is_room_upgrade(source_room.category, target.category) if source_room is not None else False
    )

    from_label = source_room.number if source_room else "non assegnata"
    if upgrade:
        action_type = ActionType.REQUEST_UPGRADE_APPROVAL
        proposal_status = ActionProposalStatus.PENDING_APPROVAL
        src_cat = CATEGORY_IT[source_room.category] if source_room else "-"
        tgt_cat = CATEGORY_IT[target.category]
        summary = (
            f"Richiesta approvazione Direzione: sposta {reservation.guest_name} da "
            f"{from_label} ({src_cat}) → {target.number} ({tgt_cat}) · Upgrade gratuito"
        )
    else:
        action_type = ActionType.MOVE_GUEST_ROOM
        proposal_status = ActionProposalStatus.PROPOSED
        tgt_cat = CATEGORY_IT[target.category]
        hk_note = f" · Avviso riassetto Housekeeping su {source_room.number}" if source_room else ""
        summary = (
            f"Sposta {reservation.guest_name} da {from_label} → {target.number} · "
            f"Categoria {tgt_cat}{hk_note}"
        )

    proposal = ActionProposal(
        property_id=ctx.property_id,
        proposed_by=ctx.user.id,
        action_type=action_type.value,
        payload={
            "reservation_id": str(reservation.id),
            "guest_name": reservation.guest_name,
            "from_room": from_label,
            "target_room": target.number,
            "from_category": source_room.category.value if source_room else None,
            "target_category": target.category.value,
            "reason": args.reason.strip(),
        },
        summary_text=summary[:500],
        requires_manager_approval=upgrade,
        status=proposal_status.value,
        idempotency_key=f"move:{reservation.id}:{target.number}:{secrets.token_hex(6)}",
    )
    db.add(proposal)
    await db.flush()
    state.proposals.append(proposal)

    return True, json.dumps(
        {
            "proposal_id": str(proposal.id),
            "status": proposal.status,
            "requires_manager_approval": proposal.requires_manager_approval,
            "summary": proposal.summary_text,
            "note": "Azione NON ancora eseguita: l'operatore deve cliccare Conferma.",
        },
        ensure_ascii=False,
    )


async def _create_ticket_proposal(
    args: ProposeServiceTicketArgs,
    *,
    ctx: PropertyContext,
    db: AsyncSession,
    pms: PMSAdapter,
    state: ToolExecutionState,
) -> tuple[bool, str]:
    room = await pms.get_room_and_reservation(ctx.property_id, args.room_number)
    dept_label = DEPT_IT[args.department]
    summary = f"Apri ticket {dept_label} su camera {room.number}: {args.summary.strip()}"

    proposal = ActionProposal(
        property_id=ctx.property_id,
        proposed_by=ctx.user.id,
        action_type=ActionType.CREATE_TICKET.value,
        payload={
            "room_number": room.number,
            "department": args.department.value,
            "priority": args.priority.value,
            "summary": args.summary.strip(),
        },
        summary_text=summary[:500],
        requires_manager_approval=False,
        status=ActionProposalStatus.PROPOSED.value,
        idempotency_key=f"ticket:{room.number}:{args.department.value}:{secrets.token_hex(6)}",
    )
    db.add(proposal)
    await db.flush()
    state.proposals.append(proposal)

    return True, json.dumps(
        {
            "proposal_id": str(proposal.id),
            "status": proposal.status,
            "requires_manager_approval": False,
            "summary": proposal.summary_text,
            "note": "Segnalazione NON ancora aperta: l'operatore deve cliccare Conferma.",
        },
        ensure_ascii=False,
    )
