from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import (
    HousekeepingStatus,
    ReservationSource,
    ReservationStatus,
    Role,
    RoomCategory,
    TicketDepartment,
    TicketPriority,
    TicketStatus,
)
from app.models.pms import Reservation, Room, ServiceTicket
from app.models.property import Property
from app.services.pms import (
    MiniPMSAdapter,
    PMSConflictError,
    PMSUpgradeApprovalRequiredError,
)
from tests.conftest import create_user_with_membership, login_client


async def _seed_pms_world(
    db: AsyncSession,
) -> tuple[Property, Property, dict[str, Room], Reservation]:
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
    r306 = Room(
        property_id=aurora.id,
        number="306",
        floor=3,
        category=RoomCategory.STANDARD.value,
        housekeeping_status=HousekeepingStatus.DIRTY.value,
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
    r402 = Room(
        property_id=aurora.id,
        number="402",
        floor=4,
        category=RoomCategory.DELUXE.value,
        housekeeping_status=HousekeepingStatus.OUT_OF_ORDER.value,
        base_rate=Decimal("280.00"),
    )
    sole_101 = Room(
        property_id=sole.id,
        number="101",
        floor=1,
        category=RoomCategory.STANDARD.value,
        housekeeping_status=HousekeepingStatus.CLEAN.value,
        base_rate=Decimal("140.00"),
    )
    db.add_all([r203, r305, r306, r401, r402, sole_101])
    await db.flush()

    res_mario = Reservation(
        property_id=aurora.id,
        guest_name="Mario Rossi",
        room_id=r203.id,
        check_in=today - timedelta(days=1),
        check_out=today + timedelta(days=2),
        source=ReservationSource.DIRECT.value,
        rate_plan="BB_FLEX",
        notes="Preferenza piano alto, sensibile ai rumori",
        status=ReservationStatus.CHECKED_IN.value,
    )
    db.add(res_mario)
    await db.commit()
    await db.refresh(res_mario)

    rooms = {
        "203": r203,
        "305": r305,
        "306": r306,
        "401": r401,
        "402": r402,
        "sole_101": sole_101,
    }
    return aurora, sole, rooms, res_mario


async def test_mini_pms_availability_and_transactional_room_move(
    db_session: AsyncSession,
) -> None:
    aurora, _, rooms, res_mario = await _seed_pms_world(db_session)
    actor = await create_user_with_membership(
        db_session,
        email="desk@aurora.it",
        full_name="Giulia Rossi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )
    pms = MiniPMSAdapter(db_session)
    today = date.today()

    # 1. Availability excludes occupied (203), dirty (306), and out_of_order (402)
    clean_standard = await pms.find_available_rooms(
        aurora.id,
        check_in=today,
        check_out=today + timedelta(days=2),
        category=RoomCategory.STANDARD,
        only_clean=True,
    )
    assert [r.number for r in clean_standard] == ["305"]

    # Including non-clean shows 305 and 306, still excluding occupied 203 and OOO 402
    any_standard = await pms.find_available_rooms(
        aurora.id,
        check_in=today,
        check_out=today + timedelta(days=2),
        category=RoomCategory.STANDARD,
        only_clean=False,
    )
    assert [r.number for r in any_standard] == ["305", "306"]

    # 2. Moving into a dirty room fails with PMSConflictError
    with pytest.raises(PMSConflictError, match="not clean"):
        await pms.move_guest_room(
            aurora.id,
            reservation_id=res_mario.id,
            target_room_number="306",
            reason="Rumore",
            actor_user_id=actor.id,
        )

    # 3. Moving into an out-of-order room fails with PMSConflictError
    with pytest.raises(PMSConflictError, match="out of order"):
        await pms.move_guest_room(
            aurora.id,
            reservation_id=res_mario.id,
            target_room_number="402",
            reason="Rumore",
            actor_user_id=actor.id,
        )

    # 4. Upgrading Standard -> Suite without manager approval raises error
    with pytest.raises(PMSUpgradeApprovalRequiredError):
        await pms.move_guest_room(
            aurora.id,
            reservation_id=res_mario.id,
            target_room_number="401",
            reason="Rumore",
            actor_user_id=actor.id,
            allow_upgrade=False,
        )

    # 5. Same-category move 203 -> 305 succeeds atomically, marks 203 dirty & opens HK ticket
    move = await pms.move_guest_room(
        aurora.id,
        reservation_id=res_mario.id,
        target_room_number="305",
        reason="Rumore condizionatore su 203",
        actor_user_id=actor.id,
    )
    assert move.from_room_number == "203"
    assert move.to_room_number == "305"
    assert move.is_upgrade is False
    assert move.reservation.room_number == "305"
    assert move.housekeeping_ticket is not None
    assert move.housekeeping_ticket.room_number == "203"
    assert move.housekeeping_ticket.department == TicketDepartment.HOUSEKEEPING

    room_203 = await pms.get_room_and_reservation(aurora.id, "203")
    room_305 = await pms.get_room_and_reservation(aurora.id, "305")
    assert room_203.housekeeping_status == HousekeepingStatus.DIRTY
    assert room_203.is_occupied is False
    assert room_203.open_ticket_count == 1
    assert room_305.is_occupied is True
    assert room_305.active_reservation is not None
    assert room_305.active_reservation.guest_name == "Mario Rossi"

    # 6. Upgrade WITH manager approval (allow_upgrade=True) succeeds
    upgrade_move = await pms.move_guest_room(
        aurora.id,
        reservation_id=res_mario.id,
        target_room_number="401",
        reason="Upgrade approvato dalla Direzione",
        actor_user_id=actor.id,
        allow_upgrade=True,
    )
    assert upgrade_move.is_upgrade is True
    assert upgrade_move.to_room_number == "401"

    # 7. Moving another reservation into already-occupied 401 fails with conflict
    res_other = Reservation(
        property_id=aurora.id,
        guest_name="Anna Bianchi",
        room_id=rooms["305"].id,
        check_in=today,
        check_out=today + timedelta(days=1),
        status=ReservationStatus.CHECKED_IN.value,
    )
    db_session.add(res_other)
    await db_session.commit()

    with pytest.raises(PMSConflictError, match="occupied or reserved"):
        await pms.move_guest_room(
            aurora.id,
            reservation_id=res_other.id,
            target_room_number="401",
            reason="Test overlap",
            actor_user_id=actor.id,
            allow_upgrade=True,
        )


async def test_pms_api_routes_and_cross_property_isolation(
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora, sole, rooms, _ = await _seed_pms_world(db_session)

    await create_user_with_membership(
        db_session,
        email="desk@aurora.it",
        full_name="Giulia Rossi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )
    await create_user_with_membership(
        db_session,
        email="mgr@sole.it",
        full_name="Sofia Neri",
        memberships=[(sole, Role.MANAGER, "management")],
    )

    sole_ticket = ServiceTicket(
        property_id=sole.id,
        room_id=rooms["sole_101"].id,
        department=TicketDepartment.MAINTENANCE.value,
        priority=TicketPriority.HIGH.value,
        summary="Lampadina bagno 101",
        status=TicketStatus.OPEN.value,
    )
    aurora_ticket = ServiceTicket(
        property_id=aurora.id,
        room_id=rooms["203"].id,
        department=TicketDepartment.MAINTENANCE.value,
        priority=TicketPriority.HIGH.value,
        summary="Condizionatore rumoroso in 203",
        status=TicketStatus.OPEN.value,
    )
    db_session.add_all([sole_ticket, aurora_ticket])
    await db_session.commit()

    async with make_client() as desk_client:
        csrf = await login_client(desk_client, email="desk@aurora.it")

        # List Aurora rooms -> 5 rooms, 203 occupied by Mario Rossi with 1 open ticket
        rooms_resp = await desk_client.get(f"/api/properties/{aurora.id}/pms/rooms/")
        assert rooms_resp.status_code == 200
        room_list = rooms_resp.json()
        assert len(room_list) == 5
        r203_data = next(r for r in room_list if r["number"] == "203")
        assert r203_data["is_occupied"] is True
        assert r203_data["active_reservation"]["guest_name"] == "Mario Rossi"
        assert r203_data["open_ticket_count"] == 1

        # Update room housekeeping status requires CSRF and updates room cleanly
        hk_resp = await desk_client.patch(
            f"/api/properties/{aurora.id}/pms/rooms/{rooms['306'].id}/housekeeping",
            json={"housekeeping_status": "clean"},
            headers={"X-CSRF-Token": csrf},
        )
        assert hk_resp.status_code == 200
        assert hk_resp.json()["housekeeping_status"] == "clean"

        # List and update Aurora ticket status
        tickets_resp = await desk_client.get(f"/api/properties/{aurora.id}/pms/tickets/")
        assert tickets_resp.status_code == 200
        assert len(tickets_resp.json()) == 1

        patch_ticket = await desk_client.patch(
            f"/api/properties/{aurora.id}/pms/tickets/{aurora_ticket.id}",
            json={"status": "in_progress"},
            headers={"X-CSRF-Token": csrf},
        )
        assert patch_ticket.status_code == 200
        assert patch_ticket.json()["status"] == "in_progress"

        # List reservations
        res_resp = await desk_client.get(
            f"/api/properties/{aurora.id}/pms/reservations/",
            params={"status": "checked_in"},
        )
        assert res_resp.status_code == 200
        assert len(res_resp.json()) == 1
        assert res_resp.json()[0]["guest_name"] == "Mario Rossi"

        # Cross-property isolation -> ALWAYS 404 (never 403)
        assert (await desk_client.get(f"/api/properties/{sole.id}/pms/rooms/")).status_code == 404
        assert (
            await desk_client.patch(
                f"/api/properties/{aurora.id}/pms/rooms/{rooms['sole_101'].id}/housekeeping",
                json={"housekeeping_status": "dirty"},
                headers={"X-CSRF-Token": csrf},
            )
        ).status_code == 404
        assert (
            await desk_client.patch(
                f"/api/properties/{aurora.id}/pms/tickets/{sole_ticket.id}",
                json={"status": "done"},
                headers={"X-CSRF-Token": csrf},
            )
        ).status_code == 404


async def test_front_desk_calendar_folio_and_revenue_endpoints(
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
) -> None:
    aurora, sole, _, _ = await _seed_pms_world(db_session)
    await create_user_with_membership(
        db_session,
        email="desk2@aurora.it",
        full_name="Giulia Rossi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )

    today = date.today()
    async with make_client() as client:
        csrf = await login_client(client, email="desk2@aurora.it")

        # 1. Create a new confirmed reservation arriving today in room 305 -> auto-posts room + tax
        create_resp = await client.post(
            f"/api/properties/{aurora.id}/pms/reservations/",
            json={
                "guest_name": "Elena Bianchi",
                "guest_email": "elena@example.it",
                "adults": 2,
                "room_number": "305",
                "check_in": today.isoformat(),
                "check_out": (today + timedelta(days=2)).isoformat(),
                "source": "ota",
                "partner_name": "Booking.com",
                "rate_plan": "BB_FLEX",
                "nightly_rate": "210.00",
                "city_tax_per_night": "7.00",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert create_resp.status_code == 201, create_resp.text
        created = create_resp.json()
        res_id = created["id"]
        assert created["status"] == "confirmed"
        assert created["nights"] == 2
        assert created["total_charges"] == "448.00"  # 2*210 + 2*2*7
        assert created["balance_due"] == "448.00"

        # Overlapping booking on same room 305 -> 409 Conflict
        overlap_resp = await client.post(
            f"/api/properties/{aurora.id}/pms/reservations/",
            json={
                "guest_name": "Overlap Guest",
                "room_number": "305",
                "check_in": today.isoformat(),
                "check_out": (today + timedelta(days=1)).isoformat(),
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert overlap_resp.status_code == 409

        # 2. Front Desk Today view lists Elena in arrivals & Mario Rossi in in_house
        fd_resp = await client.get(f"/api/properties/{aurora.id}/pms/front-desk/today")
        assert fd_resp.status_code == 200
        fd = fd_resp.json()
        assert [a["guest_name"] for a in fd["arrivals"]] == ["Elena Bianchi"]
        assert any(g["guest_name"] == "Mario Rossi" for g in fd["in_house"])
        assert fd["occupied_rooms"] == 2
        assert float(fd["adr_today"]) > 0

        # 3. Check-in Elena into 305 -> status becomes checked_in
        ci_resp = await client.post(
            f"/api/properties/{aurora.id}/pms/reservations/{res_id}/check-in",
            headers={"X-CSRF-Token": csrf},
        )
        assert ci_resp.status_code == 200
        assert ci_resp.json()["status"] == "checked_in"

        # 4. Post extra minibar charge + Cash payment + Visa card payment
        charge_resp = await client.post(
            f"/api/properties/{aurora.id}/pms/reservations/{res_id}/folio",
            json={
                "entry_type": "charge",
                "charge_category": "minibar",
                "description": "Minibar",
                "amount": "22.00",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert charge_resp.status_code == 201

        cash_resp = await client.post(
            f"/api/properties/{aurora.id}/pms/reservations/{res_id}/folio",
            json={
                "entry_type": "payment",
                "payment_method": "cash",
                "description": "Acconto contanti",
                "amount": "170.00",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert cash_resp.status_code == 201

        visa_resp = await client.post(
            f"/api/properties/{aurora.id}/pms/reservations/{res_id}/folio",
            json={
                "entry_type": "payment",
                "payment_method": "card",
                "card_brand": "visa",
                "description": "Saldo Visa POS",
                "amount": "300.00",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert visa_resp.status_code == 201

        folio_resp = await client.get(
            f"/api/properties/{aurora.id}/pms/reservations/{res_id}/folio"
        )
        assert folio_resp.status_code == 200
        folio = folio_resp.json()
        assert len(folio["entries"]) == 5
        assert folio["reservation"]["total_charges"] == "470.00"
        assert folio["reservation"]["total_paid"] == "470.00"
        assert folio["reservation"]["balance_due"] == "0.00"

        # 5. Check-out Elena -> room 305 becomes dirty and Housekeeping ticket is created
        co_resp = await client.post(
            f"/api/properties/{aurora.id}/pms/reservations/{res_id}/check-out",
            headers={"X-CSRF-Token": csrf},
        )
        assert co_resp.status_code == 200
        assert co_resp.json()["status"] == "checked_out"
        room_305 = (await client.get(f"/api/properties/{aurora.id}/pms/rooms/305")).json()
        assert room_305["housekeeping_status"] == "dirty"
        assert room_305["open_ticket_count"] == 1

        # 6. Occupancy Calendar returns 14 days
        cal_resp = await client.get(
            f"/api/properties/{aurora.id}/pms/calendar",
            params={"days": 14},
        )
        assert cal_resp.status_code == 200
        assert len(cal_resp.json()["daily_occupancy"]) == 14

        # 7. Revenue & POS summary shows Cash 170.00 and Visa Card 300.00
        rev_resp = await client.get(
            f"/api/properties/{aurora.id}/pms/revenue/summary",
            params={"days": 30},
        )
        assert rev_resp.status_code == 200
        rev = rev_resp.json()
        assert rev["total_collected"] == "470.00"
        cash_row = next(p for p in rev["payments_by_method"] if p["method"] == "cash")
        card_row = next(p for p in rev["payments_by_method"] if p["method"] == "card")
        visa_row = next(b for b in rev["card_brand_breakdown"] if b["brand"] == "visa")
        assert cash_row["total_amount"] == "170.00"
        assert card_row["total_amount"] == "300.00"
        assert visa_row["total_amount"] == "300.00"

        # Cross-property isolation -> 404
        assert (
            await client.get(f"/api/properties/{sole.id}/pms/front-desk/today")
        ).status_code == 404
        assert (await client.get(f"/api/properties/{sole.id}/pms/calendar")).status_code == 404
        assert (
            await client.get(f"/api/properties/{sole.id}/pms/revenue/summary")
        ).status_code == 404


async def test_same_day_turnover_requires_departing_guest_check_out(
    db_session: AsyncSession,
) -> None:
    """Regression: an arrival could be checked in while the departing guest was still in."""
    hotel = Property(name="Turnover Hotel", code="TURN", star_rating=3)
    db_session.add(hotel)
    await db_session.flush()
    for number in ("11", "12", "13"):
        db_session.add(
            Room(
                property_id=hotel.id,
                number=number,
                floor=1,
                category=RoomCategory.STANDARD.value,
                housekeeping_status=HousekeepingStatus.CLEAN.value,
                base_rate=Decimal("100.00"),
            )
        )
    await db_session.commit()
    actor = await create_user_with_membership(
        db_session,
        email="turnover@test.it",
        full_name="Turnover Desk",
        memberships=[(hotel, Role.FRONT_DESK, "front_desk")],
    )
    pms = MiniPMSAdapter(db_session)
    today = date.today()

    departing = await pms.create_reservation(
        hotel.id,
        guest_name="Elena Partenza",
        check_in=today - timedelta(days=2),
        check_out=today,
        room_number="11",
    )
    await pms.check_in_reservation(hotel.id, departing.id, actor_user_id=actor.id)
    arriving = await pms.create_reservation(  # same room, same day: a valid booking
        hotel.id,
        guest_name="Hans Arrivo",
        check_in=today,
        check_out=today + timedelta(days=2),
        room_number="11",
    )
    # Room 13: a guest departing today; room 12: a guest who arrived today.
    departing_13 = await pms.create_reservation(
        hotel.id,
        guest_name="Paola Uscita",
        check_in=today - timedelta(days=1),
        check_out=today,
        room_number="13",
    )
    await pms.check_in_reservation(hotel.id, departing_13.id, actor_user_id=actor.id)
    other = await pms.create_reservation(
        hotel.id,
        guest_name="Luca Altro",
        check_in=today,
        check_out=today + timedelta(days=1),
        room_number="12",
    )
    await pms.check_in_reservation(hotel.id, other.id, actor_user_id=actor.id)

    # Room 11 is not "ready now" while Elena is still in house...
    ready = await pms.find_available_rooms(
        hotel.id, check_in=today, check_out=today + timedelta(days=2), only_clean=True
    )
    assert "11" not in {r.number for r in ready}
    # ...so neither the arrival's check-in nor moving an in-house guest there is allowed.
    with pytest.raises(PMSConflictError, match="still occupied by Elena Partenza"):
        await pms.check_in_reservation(hotel.id, arriving.id, actor_user_id=actor.id)
    # Dates do not overlap (13 frees up today), but Paola has not checked out yet.
    with pytest.raises(PMSConflictError, match="still occupied by Paola Uscita"):
        await pms.move_guest_room(
            hotel.id,
            reservation_id=other.id,
            target_room_number="13",
            reason="test",
            actor_user_id=actor.id,
        )

    # After check-out and cleaning, the arrival checks in normally.
    await pms.check_out_reservation(hotel.id, departing.id, actor_user_id=actor.id)
    room_11 = await pms.get_room_and_reservation(hotel.id, "11")
    await pms.update_room_housekeeping(
        hotel.id, room_id=room_11.id, status=HousekeepingStatus.CLEAN
    )
    checked_in = await pms.check_in_reservation(hotel.id, arriving.id, actor_user_id=actor.id)
    assert checked_in.status == ReservationStatus.CHECKED_IN
    assert checked_in.room_number == "11"
