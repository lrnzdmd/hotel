"""Tassa di soggiorno: one rule for bookings, folio suggestions and Copilot estimates.

Each Comune sets its own rate per person per night, a maximum number of taxed nights and
exemptions; the hotel configures them in its settings (Property). There is deliberately no
built-in table of rates: they change every year and the operator must own them.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.models.property import Property


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class CityTaxPolicy:
    rate: Decimal
    max_nights: int | None = None
    children_exempt: bool = True

    @classmethod
    def of(cls, prop: Property | None, *, rate: Decimal | None = None) -> CityTaxPolicy:
        """The hotel's rules; `rate` overrides the per-night rate (the booking's own snapshot)."""
        if prop is None:
            return cls(rate=_q2(rate or Decimal("0")))
        return cls(
            rate=_q2(rate if rate is not None else prop.city_tax_per_night),
            max_nights=prop.city_tax_max_nights,
            children_exempt=prop.city_tax_children_exempt,
        )

    def taxable_guests(self, adults: int, children: int = 0) -> int:
        return adults + (0 if self.children_exempt else children)

    def taxable_nights(self, nights: int) -> int:
        nights = max(0, nights)
        return min(nights, self.max_nights) if self.max_nights else nights

    def amount(self, adults: int, children: int, nights: int) -> Decimal:
        return _q2(self.rate * self.taxable_guests(adults, children) * self.taxable_nights(nights))

    def describe(self, adults: int, children: int, nights: int) -> str:
        guests = self.taxable_guests(adults, children)
        taxed = self.taxable_nights(nights)
        who = f"{guests} {'persona' if guests == 1 else 'persone'}"
        when = f"{taxed} {'notte' if taxed == 1 else 'notti'}"
        cap = f", max {self.max_nights}" if self.max_nights and nights > self.max_nights else ""
        return f"Tassa di soggiorno ({who} × {when}{cap} × €{self.rate})"
