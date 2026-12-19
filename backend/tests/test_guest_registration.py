"""Guest cards from ID document scans: MRZ checks, API flow, privacy purge."""

import base64
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.copilot import AuditEvent
from app.models.enums import GuestDocumentType, ReservationStatus
from app.models.pms import GuestRegistration, Reservation
from app.models.property import Property
from app.models.user import User
from app.services.document_scan import build_scan_result, get_vision_client
from app.services.mrz import MRZHints, check_digit, parse_mrz
from app.services.pms import GuestRegistrationData, MiniPMSAdapter
from app.services.pms.guest_registry import purge_expired_guest_registrations
from tests.conftest import login_client
from tests.test_agent_tools import TODAY, _seed

# ICAO 9303 specimens (fictional "Utopia" documents).
TD3 = [
    "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<",
    "L898902C36UTO7408122F1204159ZE184226B<<<<<10",
]
TD1 = [
    "I<UTOD231458907<<<<<<<<<<<<<<<",
    "7408122F1204159UTO<<<<<<<<<<<6",
    "ERIKSSON<<ANNA<MARIA<<<<<<<<<<",
]
# A fictional German passport with valid check digits.
WEBER = [
    "P<D<<WEBER<<HANS<<<<<<<<<<<<<<<<<<<<<<<<<<<<",
    "C01X00T478D<<7001017M3101012<<<<<<<<<<<<<<<2",
]


def test_mrz_specimens_and_check_digits() -> None:
    assert check_digit("L898902C3") == 6
    passport = parse_mrz(TD3)
    assert passport is not None and passport.valid
    assert (passport.last_name, passport.first_name) == ("ERIKSSON", "ANNA MARIA")
    assert passport.birth_date == date(1974, 8, 12)
    assert passport.sex == "F"
    card = parse_mrz(TD1)
    assert card is not None and card.valid
    assert card.format == "TD1" and card.document_number == "D23145890"

    wrong_digit = parse_mrz([WEBER[0], WEBER[1].replace("C01X00T47", "C01X00T41")])
    assert wrong_digit is not None and not wrong_digit.valid
    assert "document_number" in wrong_digit.failed_checks


def test_mrz_repairs_a_dropped_character_only_when_unambiguous() -> None:
    dropped = WEBER[1].replace("7001017M", "700101M")  # the model skipped a check digit
    # Several repairs pass the checks: without the printed side nothing is guessed...
    unsure = parse_mrz([WEBER[0], dropped])
    assert unsure is not None and not unsure.valid
    # ...with the printed birth date the right repair is picked.
    sure = parse_mrz([WEBER[0], dropped], MRZHints(birth_date=date(1970, 1, 1)))
    assert sure is not None and sure.valid
    assert sure.expiry_date == date(2031, 1, 1)
    # Miscounted fillers are fixed without hints.
    short = parse_mrz(["P<D<<WEBER<<HANS<<<<<", WEBER[1].replace("<<<<<<", "<<", 1)])
    assert short is not None and short.valid


def test_scan_merges_printed_fields_with_the_mrz() -> None:
    raw: dict[str, Any] = {
        "document_type": "passport",
        "last_name": "WEBER",
        "first_name": "HANS",
        "sex": "M",
        "birth_date": "01.01.1970",
        "birth_place": "MÜNCHEN",
        "birth_country": "DEUTSCHLAND",
        "citizenship": "DEUTSCH",
        "document_number": "C01X00T478D",  # misread on the printed side
        "document_issuer": "STADT MÜNCHEN",
        "document_expiry": "2031-01-01",
        "mrz_lines": [WEBER[0], WEBER[1].replace("7001017M", "700101M")],
    }
    result = build_scan_result(raw, today=date(2026, 12, 19))
    assert result.mrz_valid and result.warnings == []
    assert result.fields["document_number"] == "C01X00T47"
    assert result.fields["last_name"] == "Weber"
    assert result.fields["birth_place"] == "München"
    assert result.fields["citizenship"] == "Germania"
    assert result.fields["birth_country"] == "Germania"
    assert {"document_number", "birth_date", "document_expiry"} <= set(result.verified_fields)

    expired = build_scan_result(
        {**raw, "mrz_lines": [], "document_expiry": "2020-05-01"}, today=date(2026, 12, 19)
    )
    assert any("scaduto" in w for w in expired.warnings)
    assert any("Nessuna banda" in w for w in expired.warnings)
    assert expired.verified_fields == []


class _FakeVision:
    def __init__(self) -> None:
        self.image_counts: list[int] = []

    async def extract(self, images: list[tuple[str, bytes]], prompt: str) -> dict[str, Any]:
        self.image_counts.append(len(images))
        return {
            "document_type": "id_card",
            "last_name": "BIANCHI",
            "first_name": "GIULIA",
            "sex": "F",
            "birth_date": "1985-03-12",
            "birth_place": "FIRENZE (FI)",
            "birth_country": "ITALIA",
            "citizenship": "ITALIA",
            "document_number": "CA12345AB",
            "document_issuer": "COMUNE DI FIRENZE",
            "document_expiry": "2032-03-10",
            "mrz_lines": [
                "C<ITACA12345AB8<<<<<<<<<<<<<<<",
                "8503127F3203101ITA<<<<<<<<<<<6",
                "BIANCHI<<GIULIA<<<<<<<<<<<<<<<",
            ],
        }


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _no_files(directory: str) -> bool:
    path = Path(directory)
    return not path.exists() or not any(p.is_file() for p in path.rglob("*"))


async def test_scan_and_register_guests_api(
    app: FastAPI,
    make_client: Callable[[], AsyncClient],
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    hotel, pms = await _seed(db_session)
    rossi = (await pms.list_reservations(hotel.id, room_number="101"))[0]  # 2 adults, in house
    vision = _FakeVision()
    app.dependency_overrides[get_vision_client] = lambda: vision
    base = f"/api/properties/{hotel.id}/pms/reservations/{rossi.id}/guests"

    async with make_client() as desk:
        csrf = {"X-CSRF-Token": await login_client(desk, email="desk@test.it")}

        not_image = await desk.post(
            f"{base}/scan", json={"front": _b64(b"%PDF-1.4 fake")}, headers=csrf
        )
        assert not_image.status_code == 415

        scan = await desk.post(
            f"{base}/scan",
            json={"front": "data:image/jpeg;base64," + _b64(JPEG), "back": _b64(JPEG)},
            headers=csrf,
        )
        assert scan.status_code == 200, scan.text
        body = scan.json()
        assert vision.image_counts == [2]
        assert body["mrz_valid"] is True
        assert body["fields"]["last_name"] == "Bianchi"
        assert body["fields"]["document_type"] == "id_card"
        assert body["fields"]["document_issuer"] == "Comune di Firenze"
        assert body["retention_days"] == test_settings.guest_registration_retention_days
        # Nothing was stored: no guest card, no file on disk.
        assert (await desk.get(base)).json() == []
        assert _no_files(test_settings.upload_dir)

        lead = await desk.post(base, json={**body["fields"], "source": "scan"}, headers=csrf)
        assert lead.status_code == 201, lead.text
        assert lead.json()["is_primary"] is True
        assert lead.json()["missing_fields"] == []
        assert lead.json()["purge_after"] == str(rossi.check_out + timedelta(days=30))

        partner = await desk.post(
            base, json={"last_name": "Rossi", "first_name": "Mario"}, headers=csrf
        )
        assert partner.status_code == 201
        assert partner.json()["is_primary"] is False
        assert "birth_date" in partner.json()["missing_fields"]
        assert "document_number" not in partner.json()["missing_fields"]

        third = await desk.post(base, json={"last_name": "X", "first_name": "Y"}, headers=csrf)
        assert third.status_code == 409  # only 2 guests on this booking

        # Promoting the partner to lead guest demotes the other one.
        promoted = await desk.put(
            f"{base}/{partner.json()['id']}",
            json={"last_name": "Rossi", "first_name": "Mario", "is_primary": True},
            headers=csrf,
        )
        assert promoted.status_code == 200
        guests = (await desk.get(base)).json()
        assert [g["first_name"] for g in guests] == ["Mario", "Giulia"]
        assert "document_number" in guests[0]["missing_fields"]

        deleted = await desk.delete(f"{base}/{guests[0]['id']}", headers=csrf)
        assert deleted.status_code == 204
        remaining = (await desk.get(base)).json()
        assert len(remaining) == 1 and remaining[0]["is_primary"] is True

    events = (
        (
            await db_session.execute(
                select(AuditEvent).where(AuditEvent.event_type.like("pms.guest.%"))
            )
        )
        .scalars()
        .all()
    )
    assert events
    for event in events:  # the audit trail never holds identity data
        assert "Bianchi" not in str(event.event_metadata)
        assert "CA12345AB" not in str(event.event_metadata)


async def test_guest_cards_are_isolated_per_property(
    make_client: Callable[[], AsyncClient], db_session: AsyncSession
) -> None:
    hotel, pms = await _seed(db_session)
    rossi = (await pms.list_reservations(hotel.id, room_number="101"))[0]
    other, _ = await _seed_other(db_session)
    async with make_client() as desk:
        csrf = {"X-CSRF-Token": await login_client(desk, email="desk@test.it")}
        resp = await desk.get(f"/api/properties/{hotel.id}/pms/reservations/{other}/guests")
        assert resp.status_code == 404
        resp = await desk.post(
            f"/api/properties/{hotel.id}/pms/reservations/{other}/guests",
            json={"last_name": "A", "first_name": "B"},
            headers=csrf,
        )
        assert resp.status_code == 404
        ok = await desk.get(f"/api/properties/{hotel.id}/pms/reservations/{rossi.id}/guests")
        assert ok.status_code == 200


async def _seed_other(db: AsyncSession) -> tuple[UUID, MiniPMSAdapter]:
    other = Property(name="Altro Hotel", code="OTHER", star_rating=3)
    db.add(other)
    await db.commit()
    pms = MiniPMSAdapter(db)
    res = await pms.create_reservation(
        other.id, guest_name="Ospite Altrui", check_in=TODAY, check_out=TODAY + timedelta(days=1)
    )
    return res.id, pms


async def test_purge_and_night_audit_warning(db_session: AsyncSession) -> None:
    hotel, pms = await _seed(db_session)
    pid = hotel.id
    rossi = (await pms.list_reservations(pid, room_number="101"))[0]
    verdi = (await pms.list_reservations(pid, room_number="102"))[0]

    report = await pms.get_night_audit(pid, TODAY)
    assert any("senza scheda ospite" in w for w in report.warnings)

    user_id = (await db_session.execute(select(User.id))).scalars().first()
    assert user_id is not None
    card = GuestRegistrationData(
        last_name="Rossi",
        first_name="Mario",
        document_type=GuestDocumentType.ID_CARD,
        document_number="CA00000AA",
    )
    await pms.save_guest_registration(pid, rossi.id, card, actor_user_id=user_id)
    await pms.save_guest_registration(pid, verdi.id, card, actor_user_id=user_id)
    report = await pms.get_night_audit(pid, TODAY)
    assert not any("senza scheda ospite" in w for w in report.warnings)

    # Still in house: kept. Long after check-out: purged. Cancelled booking: purged at once.
    assert await purge_expired_guest_registrations(db_session, today=TODAY) == 0
    verdi_row = await db_session.get(Reservation, verdi.id)
    assert verdi_row is not None
    verdi_row.status = ReservationStatus.CANCELLED.value
    await db_session.commit()
    assert await purge_expired_guest_registrations(db_session, today=TODAY) == 1

    later = rossi.check_out + timedelta(days=30)
    assert await purge_expired_guest_registrations(db_session, today=later - timedelta(days=1)) == 0
    assert await purge_expired_guest_registrations(db_session, today=later) == 1
    assert (await db_session.execute(select(GuestRegistration))).first() is None

    purged = (
        (
            await db_session.execute(
                select(AuditEvent).where(AuditEvent.event_type == "pms.guest.purged")
            )
        )
        .scalars()
        .all()
    )
    assert sum(e.event_metadata["count"] for e in purged) == 2


async def test_available_rooms_for_a_manual_room_change(
    make_client: Callable[[], AsyncClient], db_session: AsyncSession
) -> None:
    hotel, pms = await _seed(db_session)
    verdi = (await pms.list_reservations(hotel.id, room_number="102"))[0]
    url = f"/api/properties/{hotel.id}/pms/rooms/available"
    params = {
        "check_in": str(verdi.check_in),
        "check_out": str(verdi.check_out),
        "exclude_reservation_id": str(verdi.id),
    }
    async with make_client() as desk:
        await login_client(desk, email="desk@test.it")
        free = await desk.get(url, params=params)
        assert free.status_code == 200
        # 101 is taken by Rossi (in house) for those nights; 102 is Verdi's own room.
        assert [r["number"] for r in free.json()] == ["102", "103", "201", "301"]
        now = await desk.get(url, params={**params, "only_clean": "true"})
        assert [r["number"] for r in now.json()] == ["102", "103", "301"]  # 201 is dirty
        bad = await desk.get(url, params={**params, "check_out": str(verdi.check_in)})
        assert bad.status_code == 409
