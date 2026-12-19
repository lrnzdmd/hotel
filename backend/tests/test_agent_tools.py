"""End-to-end tests for the Copilot agent tools.

Each tool call goes through the real chat endpoint (scripted LLM) and every action card is
confirmed through the real HITL endpoint, then the PMS state is checked.
"""

import json
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import (
    HousekeepingStatus,
    ReservationStatus,
    Role,
    RoomCategory,
    TicketDepartment,
    TicketStatus,
)
from app.models.pms import Room
from app.models.property import Property
from app.models.user import User
from app.services.agent_tools import tools_for_role
from app.services.llm import LLMCompletion, LLMToolCall, get_chat_llm_client
from app.services.pms.mini_pms import MiniPMSAdapter
from tests.conftest import create_user_with_membership, login_client
from tests.test_copilot_and_actions import ScriptedLLMClient, _parse_sse

TODAY = date.today()


async def _seed(db: AsyncSession) -> tuple[Property, MiniPMSAdapter]:
    hotel = Property(
        name="Hotel Test", code="TEST", star_rating=4, city_tax_per_night=Decimal("7.00")
    )
    db.add(hotel)
    await db.flush()
    for number, floor, cat, hk, rate in [
        ("101", 1, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "150.00"),
        ("102", 1, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "150.00"),
        ("103", 1, RoomCategory.STANDARD, HousekeepingStatus.CLEAN, "150.00"),
        ("201", 2, RoomCategory.SUPERIOR, HousekeepingStatus.DIRTY, "200.00"),
        ("301", 3, RoomCategory.SUITE, HousekeepingStatus.CLEAN, "400.00"),
    ]:
        db.add(
            Room(
                property_id=hotel.id,
                number=number,
                floor=floor,
                category=cat.value,
                housekeeping_status=hk.value,
                base_rate=Decimal(rate),
            )
        )
    await db.commit()

    desk: User = await create_user_with_membership(
        db,
        email="desk@test.it",
        full_name="Desk User",
        memberships=[(hotel, Role.FRONT_DESK, "front_desk")],
    )
    await create_user_with_membership(
        db,
        email="mgr@test.it",
        full_name="Manager User",
        memberships=[(hotel, Role.MANAGER, "management")],
    )

    pms = MiniPMSAdapter(db)
    rossi = await pms.create_reservation(
        hotel.id,
        guest_name="Mario Rossi",
        check_in=TODAY - timedelta(days=1),
        check_out=TODAY + timedelta(days=2),
        room_number="101",
        adults=2,
    )
    await pms.check_in_reservation(hotel.id, rossi.id, actor_user_id=desk.id)
    await pms.create_reservation(
        hotel.id,
        guest_name="Anna Verdi",
        check_in=TODAY,
        check_out=TODAY + timedelta(days=2),
        room_number="102",
        adults=1,
    )
    await pms.create_reservation(
        hotel.id,
        guest_name="Luca Neri",
        check_in=TODAY + timedelta(days=3),
        check_out=TODAY + timedelta(days=5),
        adults=2,
    )
    return hotel, pms


class _Agent:
    """Drives one tool call per chat turn and confirms the resulting cards."""

    def __init__(self, app: FastAPI, client: AsyncClient, csrf: str, property_id: str) -> None:
        self.app = app
        self.client = client
        self.csrf = csrf
        self.property_id = property_id

    async def call(
        self, name: str, args: dict[str, Any], message: str | None = None
    ) -> tuple[dict[str, Any], list[Any]]:
        captured: list[str] = []

        def scripted(messages: list[dict[str, Any]], turn: int) -> LLMCompletion:
            if turn == 0:
                return LLMCompletion(
                    content="", tool_calls=[LLMToolCall(id="t", name=name, arguments=args)]
                )
            captured.append(messages[-1]["content"])
            return LLMCompletion(content="fatto")

        self.app.dependency_overrides[get_chat_llm_client] = lambda: ScriptedLLMClient(scripted)
        resp = await self.client.post(
            f"/api/properties/{self.property_id}/chat/stream",
            json={"message": message or f"test {name}"},
            headers={"X-CSRF-Token": self.csrf},
        )
        assert resp.status_code == 200, resp.text
        proposals = [d["proposal"] for e, d in _parse_sse(resp.text) if e == "action_proposal"]
        return json.loads(captured[0]), proposals

    async def confirm(self, proposal: dict[str, Any], client: AsyncClient | None = None) -> Any:
        c = client or self.client
        csrf = self.csrf if client is None else await login_client(c, email="mgr@test.it")
        resp = await c.post(
            f"/api/properties/{self.property_id}/actions/{proposal['id']}/confirm",
            headers={"X-CSRF-Token": csrf},
        )
        assert resp.status_code == 200, resp.text
        return resp.json()


def test_tools_are_filtered_by_role() -> None:
    desk = {t["function"]["name"] for t in tools_for_role(Role.FRONT_DESK)}
    back = {t["function"]["name"] for t in tools_for_role(Role.BACK_OFFICE)}
    mgr = {t["function"]["name"] for t in tools_for_role(Role.MANAGER)}
    assert "get_day_overview" in desk and "propose_check_in" in desk
    assert "get_revenue_summary" not in desk and "get_revenue_summary" in back
    assert "get_management_insights" not in back and "get_management_insights" in mgr
    for tool in tools_for_role(Role.MANAGER):
        assert "title" not in json.dumps(tool["function"]["parameters"])


async def test_read_tools(
    app: FastAPI, make_client: Callable[[], AsyncClient], db_session: AsyncSession
) -> None:
    hotel, _pms = await _seed(db_session)
    async with make_client() as client:
        agent = _Agent(app, client, await login_client(client, email="desk@test.it"), str(hotel.id))

        day, _ = await agent.call("get_day_overview", {"day": "oggi"})
        assert day["arrivals_count"] == 1
        assert day["arrivals"][0]["guest_name"] == "Anna Verdi"
        assert day["in_house_guests"] == 1
        assert day["in_house"][0] == {
            "guest_name": "Mario Rossi",
            "room": "101",
            "check_out": (TODAY + timedelta(days=2)).isoformat(),
        }
        assert "adr" not in day  # front desk does not see revenue KPIs

        tomorrow, _ = await agent.call("get_day_overview", {"day": "domani"})
        assert tomorrow["date"] == (TODAY + timedelta(days=1)).isoformat()

        found, _ = await agent.call("search_reservations", {"status": "in arrivo"})
        assert {r["guest_name"] for r in found["reservations"]} == {"Anna Verdi", "Luca Neri"}

        detail, _ = await agent.call("get_reservation_details", {"guest_name": "rossi"})
        assert detail["room"] == "101"
        assert detail["account"]["balance_due"] != "€ 0.00"

        forecast, _ = await agent.call("get_occupancy_forecast", {"days": 4})
        assert len(forecast["days"]) == 4
        assert forecast["days"][3]["arrivals"] == 1  # Luca Neri

        dirty, _ = await agent.call("list_rooms", {"housekeeping_status": "da pulire"})
        assert [r["room"] for r in dirty["rooms"]] == ["201"]

        quote, _ = await agent.call(
            "find_available_rooms",
            {"check_in": "oggi", "check_out": "dopodomani", "category": "suite", "adults": 2},
        )
        assert quote["rooms"][0]["room"] == "301"
        assert quote["rooms"][0]["estimated_total"] == "€ 828.00"  # 400×2 + 7×2×2

        denied, _ = await agent.call("get_revenue_summary", {"days": 30})
        assert "error" in denied


async def test_front_desk_action_cards_execute_on_confirm(
    app: FastAPI, make_client: Callable[[], AsyncClient], db_session: AsyncSession
) -> None:
    hotel, pms = await _seed(db_session)
    pid = hotel.id
    async with make_client() as client, make_client() as mgr_client:
        agent = _Agent(app, client, await login_client(client, email="desk@test.it"), str(pid))

        # Check-in of today's arrival, found by surname only.
        out, cards = await agent.call("propose_check_in", {"guest_name": "Verdi"})
        assert "proposal_id" in out, out
        anna = (await pms.list_reservations(pid, room_number="102"))[0]
        assert anna.status == ReservationStatus.CONFIRMED  # nothing happens before Confirm
        await agent.confirm(cards[0])
        anna = (await pms.list_reservations(pid, room_number="102"))[0]
        assert anna.status == ReservationStatus.CHECKED_IN

        # Extras, late check-out and extension on Mario Rossi (room 101). The model drops the
        # guest reference: the operator's own message is used to find him.
        _, cards = await agent.call(
            "propose_folio_charge",
            {"amount": "12,50", "category": "minibar"},
            message="Mario Rossi ha preso due birre dal minibar",
        )
        assert "Mario Rossi" in cards[0]["summary_text"]
        await agent.confirm(cards[0])
        _, cards = await agent.call(
            "propose_late_checkout", {"guest_name": "Rossi", "until_time": "ore 14", "fee": 20}
        )
        assert "14:00" in cards[0]["summary_text"]
        await agent.confirm(cards[0])
        new_out = (TODAY + timedelta(days=3)).isoformat()
        _, cards = await agent.call(
            "propose_reservation_change", {"room_number": "101", "new_check_out": new_out}
        )
        assert "+1 notti" in cards[0]["summary_text"]
        await agent.confirm(cards[0])

        rossi = (await pms.list_reservations(pid, room_number="101"))[0]
        assert rossi.check_out.isoformat() == new_out
        assert rossi.notes is not None and "Late check-out" in rossi.notes
        # 150×3 room + 7×2×3 tax + 12.50 minibar + 20 late + 150 extra night + 14 extra tax
        assert rossi.total_charges == Decimal("688.50")

        # Payment of the full balance in cash, then check-out.
        _, cards = await agent.call(
            "propose_payment", {"guest_name": "Mario Rossi", "method": "contanti"}
        )
        assert "conto saldato" in cards[0]["summary_text"]
        await agent.confirm(cards[0])
        _, cards = await agent.call("propose_check_out", {"room_number": "101"})
        assert "conto saldato" in cards[0]["summary_text"]
        await agent.confirm(cards[0])
        rossi = (await pms.list_reservations(pid, room_number="101"))[0]
        assert rossi.status == ReservationStatus.CHECKED_OUT
        assert rossi.balance_due == Decimal("0.00")
        room_101 = await pms.get_room_and_reservation(pid, "101")
        assert room_101.housekeeping_status == HousekeepingStatus.DIRTY

        # Housekeeping and tickets.
        _, cards = await agent.call(
            "propose_housekeeping_update", {"rooms": "101 e 201", "status": "pulita"}
        )
        await agent.confirm(cards[0])
        for number in ("101", "201"):
            room = await pms.get_room_and_reservation(pid, number)
            assert room.housekeeping_status == HousekeepingStatus.CLEAN
        open_tickets = await pms.list_tickets(pid, status=TicketStatus.OPEN)
        assert any(t.room_number == "101" for t in open_tickets)  # check-out cleaning ticket
        _, cards = await agent.call(
            "propose_ticket_update", {"room_number": "101", "status": "risolto"}
        )
        await agent.confirm(cards[0])
        assert all(
            t.status == TicketStatus.DONE
            for t in await pms.list_tickets(pid, department=TicketDepartment.HOUSEKEEPING)
            if t.room_number == "101"
        )

        # No show is refused for a future arrival; cancellation works.
        refused, cards = await agent.call(
            "propose_cancellation", {"guest_name": "Neri", "kind": "no show"}
        )
        assert "error" in refused and not cards
        _, cards = await agent.call(
            "propose_cancellation", {"guest_name": "Neri", "reason": "disdetta telefonica"}
        )
        await agent.confirm(cards[0])
        neri = [r for r in await pms.list_reservations(pid) if r.guest_name == "Luca Neri"][0]
        assert neri.status == ReservationStatus.CANCELLED

        # Walk-in at list price, then a discounted booking that needs the manager.
        _, cards = await agent.call(
            "propose_new_reservation",
            {
                "guest_name": "Paolo Bianchi",
                "check_in": "oggi",
                "nights": 2,
                "category": "standard",
            },
        )
        assert cards[0]["status"] == "proposed"
        await agent.confirm(cards[0])
        assert any(r.guest_name == "Paolo Bianchi" for r in await pms.list_reservations(pid))

        _, cards = await agent.call(
            "propose_new_reservation",
            {
                "guest_name": "Sara Galli",
                "check_in": "domani",
                "nights": 1,
                "category": "suite",
                "nightly_rate": "300",
            },
        )
        assert cards[0]["status"] == "pending_approval"
        forbidden = await client.post(
            f"/api/properties/{pid}/actions/{cards[0]['id']}/confirm",
            headers={"X-CSRF-Token": agent.csrf},
        )
        assert forbidden.status_code == 403
        await agent.confirm(cards[0], client=mgr_client)
        galli = [r for r in await pms.list_reservations(pid) if r.guest_name == "Sara Galli"][0]
        assert galli.nightly_rate == Decimal("300.00")
