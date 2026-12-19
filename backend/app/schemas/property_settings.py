from decimal import Decimal

from pydantic import BaseModel, Field


class CityTaxSettings(BaseModel):
    """Tassa di soggiorno rules of the hotel's Comune (set by the Manager)."""

    city: str | None = Field(default=None, max_length=120)
    city_tax_per_night: Decimal = Field(ge=0, le=100, decimal_places=2)
    city_tax_max_nights: int | None = Field(default=None, ge=1, le=365)
    city_tax_children_exempt: bool = True
