"""Unit tests for the lenient input handling that keeps a local 7B model usable."""

import json
from datetime import date, timedelta
from decimal import Decimal

from app.models.enums import CardBrand, HousekeepingStatus, PaymentMethod
from app.services.agent_tools import ALL_TOOLS
from app.services.agent_tools.action_tools import ProposePaymentArgs, ProposeReservationChangeArgs
from app.services.agent_tools.common import (
    GuestRef,
    annotate_user_message,
    guest_name_matches,
    normalize_room_number,
    parse_loose_date,
    parse_money,
    parse_payment_method,
)
from app.services.agent_tools.read_tools import ListRoomsArgs

TODAY = date.today()


def test_relative_and_weekday_dates() -> None:
    assert parse_loose_date("oggi") == TODAY
    assert parse_loose_date("Domani") == TODAY + timedelta(days=1)
    assert parse_loose_date("adesso") == TODAY
    assert parse_loose_date("0000-01-01") == TODAY  # junk ISO date for "adesso"
    sunday = parse_loose_date("domenica")
    assert isinstance(sunday, date) and sunday.weekday() == 6
    assert 0 <= (sunday - TODAY).days < 7
    same_weekday_next = parse_loose_date(
        ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"][
            TODAY.weekday()
        ]
        + " prossimo"
    )
    assert same_weekday_next == TODAY + timedelta(days=7)
    assert parse_loose_date("24/12/2026") == date(2026, 12, 24)


def test_user_message_annotation() -> None:
    text = annotate_user_message("camere libere domenica? paga col bancomat")
    sunday = parse_loose_date("domenica")
    assert isinstance(sunday, date)
    assert f"domenica [{sunday.isoformat()}]" in text
    assert "bancomat [carta]" in text


def test_room_money_and_names() -> None:
    assert normalize_room_number(305) == "305"
    assert normalize_room_number("camera n. 203.") == "203"
    assert parse_money("12,50") == Decimal("12.50")
    assert parse_money("€ 1.200,00") == Decimal("1200.00")
    assert guest_name_matches("signor Rossi", "Mario Rossi")
    assert guest_name_matches("ROSSI mario", "Mario Rossi")
    assert not guest_name_matches("Bianchi", "Mario Rossi")
    assert GuestRef(guest_name="nessun nome specificato").guest_name is None
    assert GuestRef(guest_name="sconosciuto", room_number="104").room_number == "104"


def test_italian_enums_and_payment_words() -> None:
    assert ListRoomsArgs(housekeeping_status="da pulire").housekeeping_status == (  # type: ignore[arg-type]
        HousekeepingStatus.DIRTY
    )
    assert parse_payment_method("bancomat") == PaymentMethod.CARD
    pay = ProposePaymentArgs.model_validate({"room_number": "104", "method": "bancomat"})
    assert pay.method == "carta"
    assert pay.card_brand == CardBrand.PAGOBANCOMAT
    assert ProposePaymentArgs.model_validate({"method": "contanti"}).method == "contanti"
    change = ProposeReservationChangeArgs.model_validate({"guest_name": "Rossi", "extra_nights": 1})
    assert change.extra_nights == 1


def test_tool_schemas_are_compact() -> None:
    for spec in ALL_TOOLS.values():
        schema = json.dumps(spec.definition()["function"]["parameters"])
        for noise in ('"title"', '"$ref"', '"$defs"', '"maxLength"', '"null"', "reservation_id"):
            if spec.name == "propose_room_move" and noise == "reservation_id":
                continue  # kept for backwards compatibility with earlier chat turns
            assert noise not in schema, (spec.name, noise)
