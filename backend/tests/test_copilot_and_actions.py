import json
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.copilot import AuditEvent, ChatMessage
from app.models.enums import (
    HousekeepingStatus,
    ReservationSource,
    ReservationStatus,
    Role,
    RoomCategory,
)
from app.models.pms import Reservation, Room, ServiceTicket
from app.models.property import Property
from app.services.llm import LLMCompletion, LLMToolCall, get_chat_llm_client
from tests.conftest import create_user_with_membership, login_client


class ScriptedLLMClient:
    """Deterministic multi-turn LLM fake for testing tool calling and SSE streaming."""

    def __init__(self, handler: Callable[[list[dict[str, Any]], int], LLMCompletion]) -> None:
        self._handler = handler
        self.calls = 0

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.1,
    ) -> LLMCompletion:
        _ = (tools, temperature)
        turn = self.calls
        self.calls += 1
        return self._handler(messages, turn)


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_line = "{}"
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        events.append((event_name, json.loads(data_line)))
    return events


async def _seed_aurora_and_sole(
    db: AsyncSession,
) -> tuple[Property, Property, Reservation]:
    aurora = Property(name="Grand Hotel Aurora", code="AURORA", star_rating=5)
    sole = Property(name="Boutique Villa Sole", code="SOLE", star_rating=4)
    db.add_all([aurora, sole])
    await db.flush()

    today = date.today()
    r203 = Room(
        property_id=aurora.id,
        number="203",
        floor=2,
        category=RoomCategory.STANDARD.value,
        housekeeping_status=HousekeepingStatus.CLEAN.value,
        base_rate=Decimal("180.00"),
    )
    r305 = Room(
        property_id=aurora.id,
        number="305",
        floor=3,
        category=RoomCategory.STANDARD.value,
        housekeeping_status=HousekeepingStatus.CLEAN.value,
        base_rate=Decimal("180.00"),
    )
    r401 = Room(
        property_id=aurora.id,
        number="401",
        floor=4,
        category=RoomCategory.SUITE.value,
        housekeeping_status=HousekeepingStatus.CLEAN.value,
        base_rate=Decimal("420.00"),
    )
    db.add_all([r203, r305, r401])
    await db.flush()

    res_mario = Reservation(
        property_id=aurora.id,
        guest_name="Mario Rossi",
        room_id=r203.id,
        check_in=today - timedelta(days=1),
        check_out=today + timedelta(days=2),
        source=ReservationSource.DIRECT.value,
        rate_plan="BB_FLEX",
        status=ReservationStatus.CHECKED_IN.value,
    )
    db.add(res_mario)
    await db.commit()
    await db.refresh(res_mario)

    await create_user_with_membership(
        db,
        email="mgr@aurora.it",
        full_name="Elena Conti",
        memberships=[(aurora, Role.MANAGER, "management")],
    )
    await create_user_with_membership(
        db,
        email="desk@aurora.it",
        full_name="Giulia Rossi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )
    await create_user_with_membership(
        db,
        email="mgr@sole.it",
        full_name="Sofia Neri",
        memberships=[(sole, Role.MANAGER, "management")],
    )
    return aurora, sole, res_mario


async def test_copilot_tool_calling_hitl_room_move_idempotency_and_audit(
    app: FastAPI,
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora, sole, res_mario = await _seed_aurora_and_sole(db_session)
    today = date.today()

    def scripted_room_move(_messages: list[dict[str, Any]], turn: int) -> LLMCompletion:
        if turn == 0:
            return LLMCompletion(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="c1",
                        name="get_room_and_reservation",
                        arguments={"room_number": "203"},
                    ),
                    LLMToolCall(
                        id="c2",
                        name="search_hotel_docs",
                        arguments={"query": "procedura cambio camera"},
                    ),
                ],
            )
        if turn == 1:
            return LLMCompletion(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="c3",
                        name="find_available_rooms",
                        arguments={
                            "check_in": (today - timedelta(days=1)).isoformat(),
                            "check_out": (today + timedelta(days=2)).isoformat(),
                            "category": "standard",
                            "only_clean": True,
                        },
                    )
                ],
            )
        if turn == 2:
            return LLMCompletion(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="c4",
                        name="propose_room_move",
                        arguments={
                            "reservation_id": str(res_mario.id),
                            "target_room": "305",
                            "reason": "Condizionatore rumoroso in 203",
                        },
                    )
                ],
            )
        return LLMCompletion(
            content=(
                "Ho trovato la camera 305 (Standard, pulita) secondo [SOP_FrontDesk.md · p. 1]. "
                "Clicca Conferma sulla scheda per spostare Mario Rossi."
            )
        )

    app.dependency_overrides[get_chat_llm_client] = lambda: ScriptedLLMClient(scripted_room_move)

    async with (
        make_client() as mgr_client,
        make_client() as desk_client,
        make_client() as sole_client,
    ):
        mgr_csrf = await login_client(mgr_client, email="mgr@aurora.it")
        desk_csrf = await login_client(desk_client, email="desk@aurora.it")
        sole_csrf = await login_client(sole_client, email="mgr@sole.it")

        # Upload SOP so citation is produced
        up = await mgr_client.post(
            f"/api/properties/{aurora.id}/documents/",
            data={"title": "SOP Front Desk", "category": "sop", "min_role": "front_desk"},
            files={
                "file": (
                    "SOP_FrontDesk.md",
                    b"# Cambio Camera\nProcedura cambio camera: scegli stessa categoria pulita.",
                    "text/markdown",
                )
            },
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert up.status_code == 202

        # Front Desk asks Copilot to move room 203
        sse_resp = await desk_client.post(
            f"/api/properties/{aurora.id}/chat/stream",
            json={"message": "Mario Rossi nella 203 si lamenta del rumore, spostiamolo"},
            headers={"X-CSRF-Token": desk_csrf},
        )
        assert sse_resp.status_code == 200
        assert "text/event-stream" in sse_resp.headers["content-type"]

        events = _parse_sse(sse_resp.text)
        event_names = [e[0] for e in events]
        assert "session" in event_names
        assert "tool_start" in event_names
        assert "citations" in event_names
        assert "action_proposal" in event_names
        assert event_names[-1] == "done"

        proposal_event = next(
            data["proposal"] for name, data in events if name == "action_proposal"
        )
        proposal_id = proposal_event["id"]
        assert proposal_event["action_type"] == "move_guest_room"
        assert proposal_event["requires_manager_approval"] is False
        assert proposal_event["status"] == "proposed"
        assert "305" in proposal_event["summary_text"]

        # CRITICAL HITL CHECK: Mario Rossi is STILL in 203 before human clicks Confirm!
        room_203_before = (
            await desk_client.get(f"/api/properties/{aurora.id}/pms/rooms/203")
        ).json()
        assert room_203_before["is_occupied"] is True
        assert room_203_before["active_reservation"]["guest_name"] == "Mario Rossi"

        # Cross-property manager trying to confirm Aurora's proposal -> 404!
        assert (
            await sole_client.post(
                f"/api/properties/{aurora.id}/actions/{proposal_id}/confirm",
                headers={"X-CSRF-Token": sole_csrf},
            )
        ).status_code == 404
        assert (
            await sole_client.post(
                f"/api/properties/{sole.id}/actions/{proposal_id}/confirm",
                headers={"X-CSRF-Token": sole_csrf},
            )
        ).status_code == 404

        # Front Desk confirms with 1 click -> executes atomically!
        confirm_resp = await desk_client.post(
            f"/api/properties/{aurora.id}/actions/{proposal_id}/confirm",
            headers={"X-CSRF-Token": desk_csrf},
        )
        assert confirm_resp.status_code == 200, confirm_resp.text
        confirmed = confirm_resp.json()
        assert confirmed["status"] == "executed"
        assert confirmed["result"]["to_room"] == "305"
        assert confirmed["result"]["housekeeping_ticket_id"] is not None

        # Verify live PMS updated: 305 occupied by Mario Rossi, 203 dirty with 1 HK ticket
        room_305 = (await desk_client.get(f"/api/properties/{aurora.id}/pms/rooms/305")).json()
        room_203 = (await desk_client.get(f"/api/properties/{aurora.id}/pms/rooms/203")).json()
        assert room_305["is_occupied"] is True
        assert room_305["active_reservation"]["guest_name"] == "Mario Rossi"
        assert room_203["is_occupied"] is False
        assert room_203["housekeeping_status"] == "dirty"

        # Idempotency check: confirming twice does NOT duplicate tickets
        confirm_again = await desk_client.post(
            f"/api/properties/{aurora.id}/actions/{proposal_id}/confirm",
            headers={"X-CSRF-Token": desk_csrf},
        )
        assert confirm_again.status_code == 200
        assert confirm_again.json()["result"] == confirmed["result"]

        tickets = (await db_session.execute(select(ServiceTicket))).scalars().all()
        assert len(tickets) == 1

        # AuditEvent recorded for confirmed PMS action
        audits = (await db_session.execute(select(AuditEvent))).scalars().all()
        assert any(a.event_type == "action.move_guest_room.confirmed" for a in audits)


async def test_upgrade_escalation_requires_manager_approval_and_reject_works(
    app: FastAPI,
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora, _, res_mario = await _seed_aurora_and_sole(db_session)

    def scripted_upgrade(_messages: list[dict[str, Any]], turn: int) -> LLMCompletion:
        if turn == 0:
            return LLMCompletion(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="u1",
                        name="propose_room_move",
                        arguments={
                            "reservation_id": str(res_mario.id),
                            "target_room": "401",
                            "reason": "Upgrade gratuito per disagio",
                        },
                    )
                ],
            )
        return LLMCompletion(content="Ho preparato la richiesta di upgrade verso la Suite 401.")

    app.dependency_overrides[get_chat_llm_client] = lambda: ScriptedLLMClient(scripted_upgrade)

    async with make_client() as desk_client, make_client() as mgr_client:
        desk_csrf = await login_client(desk_client, email="desk@aurora.it")
        mgr_csrf = await login_client(mgr_client, email="mgr@aurora.it")

        sse_resp = await desk_client.post(
            f"/api/properties/{aurora.id}/chat/stream",
            json={"message": "Proponi upgrade gratuito in suite 401 per la 203"},
            headers={"X-CSRF-Token": desk_csrf},
        )
        assert sse_resp.status_code == 200
        events = _parse_sse(sse_resp.text)
        proposal = next(d["proposal"] for n, d in events if n == "action_proposal")
        assert proposal["action_type"] == "request_upgrade_approval"
        assert proposal["requires_manager_approval"] is True
        assert proposal["status"] == "pending_approval"

        # Front Desk CANNOT confirm an upgrade escalation -> 403!
        desk_confirm = await desk_client.post(
            f"/api/properties/{aurora.id}/actions/{proposal['id']}/confirm",
            headers={"X-CSRF-Token": desk_csrf},
        )
        assert desk_confirm.status_code == 403

        # Manager sees it in pending approval queue and approves it -> 200!
        queue = (
            await mgr_client.get(
                f"/api/properties/{aurora.id}/actions/",
                params={"pending_approval_only": "true"},
            )
        ).json()
        assert len(queue) == 1
        assert queue[0]["id"] == proposal["id"]

        mgr_confirm = await mgr_client.post(
            f"/api/properties/{aurora.id}/actions/{proposal['id']}/confirm",
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert mgr_confirm.status_code == 200
        assert mgr_confirm.json()["status"] == "executed"
        assert mgr_confirm.json()["result"]["to_room"] == "401"
        assert mgr_confirm.json()["result"]["is_upgrade"] is True

        # Rejecting an already executed proposal -> 409
        reject_executed = await mgr_client.post(
            f"/api/properties/{aurora.id}/actions/{proposal['id']}/reject",
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert reject_executed.status_code == 409


async def test_anti_hallucination_unanswered_and_role_acl_in_chat(
    app: FastAPI,
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora, _, _ = await _seed_aurora_and_sole(db_session)

    llm_spy = ScriptedLLMClient(lambda _m, _t: LLMCompletion(content="NON DOVREI ESSERE CHIAMATO"))
    app.dependency_overrides[get_chat_llm_client] = lambda: llm_spy

    async with make_client() as mgr_client, make_client() as desk_client:
        mgr_csrf = await login_client(mgr_client, email="mgr@aurora.it")
        desk_csrf = await login_client(desk_client, email="desk@aurora.it")

        # Upload a Back-Office-only contract
        up = await mgr_client.post(
            f"/api/properties/{aurora.id}/documents/",
            data={
                "title": "Contratto Alpitour 2026",
                "category": "contract_to",
                "min_role": "back_office",
                "department": "booking",
            },
            files={
                "file": (
                    "alpitour.md",
                    b"# Alpitour\nCodice segreto ALPITOUR-NET-42 penale 50%.",
                    "text/markdown",
                )
            },
            headers={"X-CSRF-Token": mgr_csrf},
        )
        assert up.status_code == 202

        # Front Desk asks in contracts mode about ALPITOUR-NET-42 -> SQL-first ACL blocks it ->
        # anti-hallucination short-circuits BEFORE calling LLM and marks unanswered=True!
        resp = await desk_client.post(
            f"/api/properties/{aurora.id}/chat/stream",
            json={"message": "Qual e la penale ALPITOUR-NET-42?", "mode": "contracts"},
            headers={"X-CSRF-Token": desk_csrf},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        done = next(d for n, d in events if n == "done")
        assert done["unanswered"] is True
        assert llm_spy.calls == 0

        tokens = "".join(d["delta"] for n, d in events if n == "token")
        assert "Non ho trovato riferimenti" in tokens

        # Verify persisted unanswered flag for Management Analytics
        saved = (
            (await db_session.execute(select(ChatMessage).where(ChatMessage.unanswered.is_(True))))
            .scalars()
            .all()
        )
        assert len(saved) == 1


async def test_room_move_resolves_guest_without_exact_reservation_id(
    app: FastAPI,
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    """Regression: local LLMs mangle UUIDs / room formats; the move must still be proposed."""
    aurora, _sole, res_mario = await _seed_aurora_and_sole(db_session)
    tool_outputs: list[str] = []

    def scripted(messages: list[dict[str, Any]], turn: int) -> LLMCompletion:
        if turn > 0:
            tool_outputs.append(messages[-1]["content"])
        calls = [
            # Hallucinated id + "camera 203" + integer target room.
            {
                "reservation_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "from_room": "camera 203",
                "target_room": 305,
                "reason": "Rumore",
            },
            # Wrong guest for the room: must be refused with who is really there.
            {"from_room": "203", "guest_name": "Luca Bianchi", "target_room": "305"},
            # Only the guest name (case/accent-insensitive).
            {"guest_name": "rossi", "target_room": "305"},
            # Non-existent target: the error must list the free rooms to retry with.
            {"from_room": "203", "target_room": "209"},
            # No target at all: first free+clean room of the same category is picked.
            {"from_room": "203"},
        ]
        if turn < len(calls):
            return LLMCompletion(
                content="",
                tool_calls=[
                    LLMToolCall(id=f"c{turn}", name="propose_room_move", arguments=calls[turn])
                ],
            )
        return LLMCompletion(content="Clicca Conferma sulla scheda.")

    app.dependency_overrides[get_chat_llm_client] = lambda: ScriptedLLMClient(scripted)
    async with make_client() as desk_client:
        desk_csrf = await login_client(desk_client, email="desk@aurora.it")
        sse_resp = await desk_client.post(
            f"/api/properties/{aurora.id}/chat/stream",
            json={"message": "Sposta Mario Rossi dalla 203 alla 305"},
            headers={"X-CSRF-Token": desk_csrf},
        )
    assert sse_resp.status_code == 200
    events = _parse_sse(sse_resp.text)
    proposals = [data["proposal"] for name, data in events if name == "action_proposal"]

    assert len(proposals) == 3
    for prop in proposals:
        assert prop["payload"]["reservation_id"] == str(res_mario.id)
        assert prop["payload"]["from_room"] == "203"
        assert prop["payload"]["target_room"] == "305"
    assert "Luca Bianchi" in tool_outputs[1]
    assert "Mario Rossi" in tool_outputs[1]
    assert "209" in tool_outputs[3]
    assert "305" in tool_outputs[3]


async def test_get_room_and_reservation_ignores_stale_past_reservation(
    db_session: AsyncSession,
) -> None:
    """Room lookup must match the Room Board: a stale past booking can't hide today's guest."""
    from app.services.pms.mini_pms import MiniPMSAdapter

    aurora, _sole, res_mario = await _seed_aurora_and_sole(db_session)
    res_mario.status = ReservationStatus.CONFIRMED.value
    db_session.add(
        Reservation(
            property_id=aurora.id,
            guest_name="Ospite Vecchio",
            room_id=res_mario.room_id,
            check_in=date.today() - timedelta(days=10),
            check_out=date.today() - timedelta(days=7),
            source=ReservationSource.DIRECT.value,
            rate_plan="BB_FLEX",
            status=ReservationStatus.CONFIRMED.value,
        )
    )
    await db_session.commit()

    room = await MiniPMSAdapter(db_session).get_room_and_reservation(aurora.id, "203")
    assert room.active_reservation is not None
    assert room.active_reservation.guest_name == "Mario Rossi"


async def test_room_lookup_accepts_guest_name(
    app: FastAPI,
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    """Regression: the model often puts the guest's surname where a room number is expected."""
    aurora, _sole, _res_mario = await _seed_aurora_and_sole(db_session)
    tool_outputs: list[str] = []

    def scripted(messages: list[dict[str, Any]], turn: int) -> LLMCompletion:
        if turn == 0:
            return LLMCompletion(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="lookup",
                        name="get_room_and_reservation",
                        arguments={"room_number": "Rossi"},
                    )
                ],
            )
        tool_outputs.append(messages[-1]["content"])
        return LLMCompletion(content="Mario Rossi è in camera 203.")

    app.dependency_overrides[get_chat_llm_client] = lambda: ScriptedLLMClient(scripted)
    async with make_client() as desk_client:
        desk_csrf = await login_client(desk_client, email="desk@aurora.it")
        sse_resp = await desk_client.post(
            f"/api/properties/{aurora.id}/chat/stream",
            json={"message": "In che camera è Rossi?"},
            headers={"X-CSRF-Token": desk_csrf},
        )
    assert sse_resp.status_code == 200
    lookup = json.loads(tool_outputs[0])
    assert lookup["guest_matches"][0]["room"] == "203"
    assert lookup["guest_matches"][0]["guest_name"] == "Mario Rossi"
