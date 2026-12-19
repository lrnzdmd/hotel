"""Per-property tassa di soggiorno settings (city, rate, max nights, children exemption).

Revision ID: 0009_property_city_tax
Revises: 0008_guest_registrations
Create Date: 2026-12-19 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_property_city_tax"
down_revision: str | Sequence[str] | None = "0008_guest_registrations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("properties", sa.Column("city", sa.String(length=120), nullable=True))
    op.add_column(
        "properties",
        sa.Column("city_tax_per_night", sa.Numeric(8, 2), server_default="0", nullable=False),
    )
    op.add_column("properties", sa.Column("city_tax_max_nights", sa.SmallInteger(), nullable=True))
    op.add_column(
        "properties",
        sa.Column(
            "city_tax_children_exempt", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
    )
    op.create_check_constraint(
        "ck_properties_city_tax_non_negative", "properties", "city_tax_per_night >= 0"
    )
    # Until now every booking got € 7.00 per adult per night: keep that until each hotel
    # sets the rate of its own Comune.
    op.execute("UPDATE properties SET city_tax_per_night = 7.00")


def downgrade() -> None:
    op.drop_constraint("ck_properties_city_tax_non_negative", "properties", type_="check")
    op.drop_column("properties", "city_tax_children_exempt")
    op.drop_column("properties", "city_tax_max_nights")
    op.drop_column("properties", "city_tax_per_night")
    op.drop_column("properties", "city")
