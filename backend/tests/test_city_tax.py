"""Tassa di soggiorno: hotel settings, booking charges and the folio suggestion."""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.city_tax import CityTaxPolicy
from app.services.pms import FolioTransactionDTO
from tests.conftest import login_client
from tests.test_agent_tools import TODAY, _seed


def test_policy_caps_nights_and_exempts_children() -> None:
    policy = CityTaxPolicy(rate=Decimal("5.00"), max_nights=7, children_exempt=True)
    assert policy.amount(adults=2, children=1, nights=10) == Decimal("70.00")
    assert policy.describe(2, 1, 10) == "Tassa di soggiorno (2 persone × 7 notti, max 7 × €5.00)"
    paying_kids = CityTaxPolicy(rate=Decimal("5.00"), children_exempt=False)
    assert paying_kids.amount(adults=2, children=1, nights=3) == Decimal("45.00")


async def test_settings_drive_new_bookings_and_the_folio_suggestion(
    make_client: Callable[[], AsyncClient], db_session: AsyncSession
) -> None:
    hotel, pms = await _seed(db_session)
    rossi = (await pms.list_reservations(hotel.id, room_number="101"))[0]  # 2 adults, 3 nights
    settings_url = f"/api/properties/{hotel.id}/settings/city-tax"
    suggest_url = f"/api/properties/{hotel.id}/pms/reservations/{rossi.id}/city-tax"

    async with make_client() as desk, make_client() as mgr:
        desk_csrf = {"X-CSRF-Token": await login_client(desk, email="desk@test.it")}
        mgr_csrf = {"X-CSRF-Token": await login_client(mgr, email="mgr@test.it")}

        # Fully charged at booking: nothing left to suggest.
        s = (await desk.get(suggest_url)).json()
        assert (s["expected_total"], s["already_charged"], s["amount"]) == (
            "42.00",
            "42.00",
            "0.00",
        )

        # After a storno of the tax line, the suggestion is the whole tax again.
        folio = await pms.get_reservation_folio(hotel.id, rossi.id)
        tax_line: FolioTransactionDTO = next(
            e for e in folio.entries if e.charge_category and e.charge_category.value == "city_tax"
        )
        await pms.post_folio_adjustment(
            hotel.id, rossi.id, reason="Prova", reverses_transaction_id=tax_line.id
        )
        s = (await desk.get(suggest_url)).json()
        assert s["amount"] == "42.00"
        assert s["description"] == "Tassa di soggiorno (2 persone × 3 notti × €7.00)"

        body = {
            "city": "Firenze",
            "city_tax_per_night": "8.00",
            "city_tax_max_nights": 2,
            "city_tax_children_exempt": True,
        }
        assert (await desk.put(settings_url, json=body, headers=desk_csrf)).status_code == 403
        saved = await mgr.put(settings_url, json=body, headers=mgr_csrf)
        assert saved.status_code == 200, saved.text
        assert (await desk.get(settings_url)).json()["city"] == "Firenze"

        # Existing bookings keep their rate (7.00) but follow the new cap; new ones use 8.00.
        s = (await desk.get(suggest_url)).json()
        assert (s["city"], s["taxable_nights"], s["amount"]) == ("Firenze", 2, "28.00")

    # The settings were saved by the API in another session: reload the hotel's row.
    await db_session.refresh(hotel)
    created = await pms.create_reservation(
        hotel.id,
        guest_name="Nuovo Ospite",
        check_in=TODAY + timedelta(days=10),
        check_out=TODAY + timedelta(days=14),
        adults=2,
        children=1,
    )
    assert created.city_tax_per_night == Decimal("8.00")
    folio = await pms.get_reservation_folio(hotel.id, created.id)
    tax = [e for e in folio.entries if e.charge_category and e.charge_category.value == "city_tax"]
    assert [e.amount for e in tax] == [Decimal("32.00")]  # 8 × 2 adults × 2 nights (cap)
