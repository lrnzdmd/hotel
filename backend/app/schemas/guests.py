from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import GuestDocumentType, GuestRegistrationSource


class GuestRegistrationFields(BaseModel):
    last_name: str | None = Field(default=None, max_length=100)
    first_name: str | None = Field(default=None, max_length=100)
    sex: Literal["M", "F"] | None = None
    birth_date: date | None = None
    birth_place: str | None = Field(default=None, max_length=120)
    birth_country: str | None = Field(default=None, max_length=80)
    citizenship: str | None = Field(default=None, max_length=80)
    document_type: GuestDocumentType | None = None
    document_number: str | None = Field(default=None, max_length=40)
    document_issuer: str | None = Field(default=None, max_length=120)
    document_expiry: date | None = None


class GuestRegistrationRequest(GuestRegistrationFields):
    last_name: str = Field(min_length=1, max_length=100)
    first_name: str = Field(min_length=1, max_length=100)
    is_primary: bool = False
    source: GuestRegistrationSource = GuestRegistrationSource.MANUAL


class GuestRegistrationResponse(GuestRegistrationFields):
    id: UUID
    reservation_id: UUID
    last_name: str
    first_name: str
    is_primary: bool
    source: GuestRegistrationSource
    missing_fields: list[str]
    purge_after: date | None
    created_at: datetime


# Base64 photos sent as JSON so they stay in memory end to end (multipart uploads above 1 MB
# would be spooled to a temporary file on disk).
_MAX_B64 = 16 * 1024 * 1024


class DocumentScanRequest(BaseModel):
    front: str = Field(min_length=8, max_length=_MAX_B64, description="Foto fronte in base64")
    back: str | None = Field(
        default=None, max_length=_MAX_B64, description="Foto retro in base64 (facoltativa)"
    )


class DocumentScanResponse(BaseModel):
    fields: GuestRegistrationFields
    verified_fields: list[str]
    mrz_found: bool
    mrz_valid: bool
    mrz_failed_checks: list[str]
    warnings: list[str]
    retention_days: int
