"""Storni / sconti on the guest bill and the night audit (chiusura giornata)."""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import (
    CardBrand,
    ChargeCategory,
    FolioEntryType,
    PaymentMethod,
    ReservationStatus,
    Role,
)
from app.services.pms import PMSConflictError
from tests.conftest import create_user_with_membership, login_client
from tests.test_agent_tools import TODAY, _Agent, _seed


async def test_storno_and_discount_keep_the_bill_consistent(db_session: AsyncSession) -> None:
    hotel, pms = await _seed(db_session)
    pid = hotel.id
    rossi = (await pms.list_reservations(pid, room_number="101"))[0]
    start = rossi.total_charges  # 150×3 room + 7×2×3 city tax
    assert start == Decimal("492.00")

    minibar = await pms.post_folio_transaction(
        pid,
        rossi.id,
        entry_type=FolioEntryType.CHARGE,
        amount=Decimal("12.50"),
        description="Minibar",
        charge_category=ChargeCategory.MINIBAR,
    )
    storno = await pms.post_folio_adjustment(
        pid, rossi.id, reason="Addebitato per errore", reverses_transaction_id=minibar.id
    )
    assert storno.entry_type == FolioEntryType.ADJUSTMENT
    assert storno.amount == Decimal("12.50")
    assert storno.charge_category == ChargeCategory.MINIBAR
    with pytest.raises(PMSConflictError):
        await pms.post_folio_adjustment(
            pid, rossi.id, reason="di nuovo", reverses_transaction_id=minibar.id
        )

    folio = await pms.get_reservation_folio(pid, rossi.id)
    assert folio.reservation.total_charges == start
    line = next(e for e in folio.entries if e.id == minibar.id)
    assert line.reversed_amount == Decimal("12.50")

    # Partial storno of the room line, never beyond what is left on it.
    room_line = next(e for e in folio.entries if e.charge_category == ChargeCategory.ROOM)
    await pms.post_folio_adjustment(
        pid,
        rossi.id,
        reason="Notte non goduta",
        reverses_transaction_id=room_line.id,
        amount=Decimal("100.00"),
    )
    with pytest.raises(PMSConflictError):
        await pms.post_folio_adjustment(
            pid,
            rossi.id,
            reason="troppo",
            reverses_transaction_id=room_line.id,
            amount=Decimal("400.00"),
        )

    # A payment recorded by mistake is reversed as a refund on the same method.
    payment = await pms.post_folio_transaction(
        pid,
        rossi.id,
        entry_type=FolioEntryType.PAYMENT,
        amount=Decimal("50.00"),
        description="Acconto",
        payment_method=PaymentMethod.CARD,
        card_brand=CardBrand.AMEX,
    )
    refund = await pms.post_folio_adjustment(
        pid, rossi.id, reason="Pagamento registrato due volte", reverses_transaction_id=payment.id
    )
    assert refund.entry_type == FolioEntryType.REFUND
    assert refund.payment_method == PaymentMethod.CARD
    assert refund.card_brand == CardBrand.AMEX

    # Discounts: bounded by what was charged in that category, a reason is mandatory.
    await pms.post_folio_adjustment(
        pid,
        rossi.id,
        reason="Cortesia per rumore",
        amount=Decimal("30.00"),
        charge_category=ChargeCategory.ROOM,
    )
    for kwargs in (
        {"reason": "troppo", "amount": Decimal("999"), "charge_category": ChargeCategory.ROOM},
        {"reason": "nessuna categoria", "amount": Decimal("5")},
        {"reason": "", "amount": Decimal("5"), "charge_category": ChargeCategory.ROOM},
    ):
        with pytest.raises(PMSConflictError):
            await pms.post_folio_adjustment(pid, rossi.id, **kwargs)  # type: ignore[arg-type]
    with pytest.raises(PMSConflictError):
        await pms.post_folio_transaction(
            pid,
            rossi.id,
            entry_type=FolioEntryType.ADJUSTMENT,
            amount=Decimal("5"),
            description="bypass",
            charge_category=ChargeCategory.ROOM,
        )

    folio = await pms.get_reservation_folio(pid, rossi.id)
    assert folio.reservation.total_charges == start - Decimal("130.00")
    assert folio.reservation.total_paid == Decimal("0.00")
    assert folio.reservation.balance_due == Decimal("362.00")
    listed = (await pms.list_reservations(pid, room_number="101"))[0]
    assert listed.balance_due == Decimal("362.00")

    revenue = await pms.get_revenue_summary(pid, days=7)
    assert revenue.total_collected == Decimal("0.00")
    assert revenue.total_extras_revenue == Decimal("0.00")
    amex = next(b for b in revenue.card_brand_breakdown if b.brand == CardBrand.AMEX)
    assert amex.total_amount == Decimal("0.00")


async def test_folio_adjustment_api_roles(
    make_client: Callable[[], AsyncClient], db_session: AsyncSession
) -> None:
    hotel, pms = await _seed(db_session)
    pid = hotel.id
    rossi = (await pms.list_reservations(pid, room_number="101"))[0]
    folio = await pms.get_reservation_folio(pid, rossi.id)
    tax_line = next(e for e in folio.entries if e.charge_category == ChargeCategory.CITY_TAX)
    url = f"/api/properties/{pid}/pms/reservations/{rossi.id}/folio/adjustments"

    async with make_client() as desk, make_client() as mgr:
        desk_csrf = await login_client(desk, email="desk@test.it")
        mgr_csrf = await login_client(mgr, email="mgr@test.it")

        discount = {"reason": "Cliente abituale", "amount": "20", "charge_category": "room"}
        denied = await desk.post(url, json=discount, headers={"X-CSRF-Token": desk_csrf})
        assert denied.status_code == 403
        allowed = await mgr.post(url, json=discount, headers={"X-CSRF-Token": mgr_csrf})
        assert allowed.status_code == 201, allowed.text
        assert allowed.json()["entry_type"] == "adjustment"

        storno = {"reason": "Ospite esente", "reverses_transaction_id": str(tax_line.id)}
        resp = await desk.post(url, json=storno, headers={"X-CSRF-Token": desk_csrf})
        assert resp.status_code == 201, resp.text
        assert resp.json()["amount"] == "42.00"
        again = await desk.post(url, json=storno, headers={"X-CSRF-Token": desk_csrf})
        assert again.status_code == 409

        body = (await desk.get(f"/api/properties/{pid}/pms/reservations/{rossi.id}/folio")).json()
        assert body["reservation"]["total_charges"] == "430.00"  # 492 - 20 - 42
        line = next(e for e in body["entries"] if e["id"] == str(tax_line.id))
        assert line["reversed_amount"] == "42.00"


async def test_night_audit_report_and_close(
    make_client: Callable[[], AsyncClient], db_session: AsyncSession
) -> None:
    hotel, pms = await _seed(db_session)
    pid = hotel.id
    desk_user = await create_user_with_membership(
        db_session,
        email="night@test.it",
        full_name="Night Auditor",
        memberships=[(hotel, Role.FRONT_DESK, "front_desk")],
    )
    # A guest who should have left today but is still checked in.
    late = await pms.create_reservation(
        pid,
        guest_name="Giulia Bassi",
        check_in=TODAY - timedelta(days=2),
        check_out=TODAY,
        room_number="103",
    )
    await pms.check_in_reservation(pid, late.id, actor_user_id=desk_user.id)
    rossi = (await pms.list_reservations(pid, room_number="101"))[0]
    await pms.post_folio_transaction(
        pid,
        rossi.id,
        entry_type=FolioEntryType.PAYMENT,
        amount=Decimal("100.00"),
        description="Acconto",
        payment_method=PaymentMethod.CASH,
    )
    minibar = await pms.post_folio_transaction(
        pid,
        rossi.id,
        entry_type=FolioEntryType.CHARGE,
        amount=Decimal("8.00"),
        description="Minibar",
        charge_category=ChargeCategory.MINIBAR,
    )
    await pms.post_folio_adjustment(
        pid,
        rossi.id,
        reason="Errore camera",
        reverses_transaction_id=minibar.id,
        actor_user_id=desk_user.id,
    )

    async with make_client() as client:
        csrf = await login_client(client, email="night@test.it")
        base = f"/api/properties/{pid}/pms/night-audit"
        report = (await client.get(base)).json()
        assert report["is_closed"] is False
        assert [r["guest_name"] for r in report["pending_arrivals"]] == ["Anna Verdi"]
        assert [r["guest_name"] for r in report["pending_departures"]] == ["Giulia Bassi"]
        cash = next(p for p in report["payments_by_method"] if p["key"] == "cash")
        assert cash["total_amount"] == "100.00"
        assert report["total_adjustments"] == "8.00"
        assert report["adjustments"][0]["reason"] == "Errore camera"
        assert report["adjustments"][0]["posted_by_name"] == "Night Auditor"
        assert any("no show" in w for w in report["warnings"])

        future = await client.post(
            f"{base}/close",
            json={"business_date": (TODAY + timedelta(days=1)).isoformat()},
            headers={"X-CSRF-Token": csrf},
        )
        assert future.status_code == 409

        closed = await client.post(
            f"{base}/close",
            json={"business_date": TODAY.isoformat(), "notes": "Cassa quadrata"},
            headers={"X-CSRF-Token": csrf},
        )
        assert closed.status_code == 200, closed.text
        result = closed.json()
        assert [r["guest_name"] for r in result["marked_no_show"]] == ["Anna Verdi"]
        assert result["audit"]["is_closed"] is True
        assert result["audit"]["closed_by_name"] == "Night Auditor"
        assert result["audit"]["pending_arrivals"] == []

        twice = await client.post(
            f"{base}/close",
            json={"business_date": TODAY.isoformat()},
            headers={"X-CSRF-Token": csrf},
        )
        assert twice.status_code == 409

    anna = (await pms.list_reservations(pid, room_number="102"))[0]
    assert anna.status == ReservationStatus.NO_SHOW
    assert anna.notes is not None and "No show" in anna.notes


async def test_copilot_storno_discount_and_close_day(
    app: FastAPI, make_client: Callable[[], AsyncClient], db_session: AsyncSession
) -> None:
    hotel, pms = await _seed(db_session)
    pid = hotel.id
    rossi = (await pms.list_reservations(pid, room_number="101"))[0]
    await pms.post_folio_transaction(
        pid,
        rossi.id,
        entry_type=FolioEntryType.CHARGE,
        amount=Decimal("9.00"),
        description="Minibar 2 birre",
        charge_category=ChargeCategory.MINIBAR,
    )

    async with make_client() as client, make_client() as mgr_client:
        agent = _Agent(app, client, await login_client(client, email="desk@test.it"), str(pid))

        # Storno: the model only says what to reverse; the line is found on the bill.
        _, cards = await agent.call(
            "propose_folio_adjustment",
            {"room_number": "101", "kind": "storno", "what": "minibar"},
            message="storna il minibar della 101, non l'ha preso lui",
        )
        assert "Storno addebito «Minibar 2 birre» € 9.00" in cards[0]["summary_text"]
        assert cards[0]["status"] == "proposed"
        await agent.confirm(cards[0])
        assert (await pms.list_reservations(pid, room_number="101"))[0].total_charges == Decimal(
            "492.00"
        )

        # Discount by the front desk needs the manager.
        _, cards = await agent.call(
            "propose_folio_adjustment",
            {"guest_name": "Rossi", "kind": "sconto", "what": "camera", "percent": 10},
        )
        assert cards[0]["status"] == "pending_approval"
        assert "€ 45.00" in cards[0]["summary_text"]
        await agent.confirm(cards[0], client=mgr_client)
        assert (await pms.list_reservations(pid, room_number="101"))[0].total_charges == Decimal(
            "447.00"
        )

        # Shortening the stay reverses the nights no longer used (room + city tax).
        _, cards = await agent.call(
            "propose_reservation_change", {"guest_name": "Rossi", "extra_nights": -1}
        )
        assert "storno automatico sul conto € 164.00" in cards[0]["summary_text"]
        await agent.confirm(cards[0])
        assert (await pms.list_reservations(pid, room_number="101"))[0].total_charges == Decimal(
            "283.00"
        )  # 447 - 150 - 14

        # Night audit report, then the close-day card marks Anna Verdi as no show.
        report, _ = await agent.call("get_night_audit", {"day": "oggi"})
        assert report["missing_arrivals_no_show_candidates"][0]["guest_name"] == "Anna Verdi"
        assert len(report["storni_and_discounts"]) == 4
        _, cards = await agent.call("propose_close_day", {})
        assert "1 no show da segnare (Anna Verdi)" in cards[0]["summary_text"]
        await agent.confirm(cards[0])
        anna = (await pms.list_reservations(pid, room_number="102"))[0]
        assert anna.status == ReservationStatus.NO_SHOW
        again, cards = await agent.call("propose_close_day", {})
        assert "error" in again and not cards
