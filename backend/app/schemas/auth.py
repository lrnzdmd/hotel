from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import Role


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
        raise ValueError("Invalid email address")
    local, _, domain = cleaned.partition("@")
    if not local or "." not in domain:
        raise ValueError("Invalid email address")
    return cleaned


class CsrfTokenResponse(BaseModel):
    csrf_token: str


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return _normalize_email(v)


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str
    is_active: bool


class PropertySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    code: str
    star_rating: int
    timezone: str
    default_language: str


class UserMembershipResponse(BaseModel):
    membership_id: UUID
    property: PropertySummary
    role: Role
    department: str


class AuthMeResponse(BaseModel):
    user: UserSummary
    memberships: list[UserMembershipResponse]
    csrf_token: str


class PropertyCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    code: str = Field(min_length=2, max_length=50, pattern=r"^[A-Za-z0-9_-]+$")
    star_rating: int = Field(default=4, ge=1, le=5)
    timezone: str = Field(default="Europe/Rome", min_length=2, max_length=64)
    default_language: str = Field(default="it", min_length=2, max_length=10)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, v: str) -> str:
        return v.strip().upper()


class PropertyWithRoleResponse(BaseModel):
    id: UUID
    name: str
    code: str
    star_rating: int
    timezone: str
    default_language: str
    role: Role
    department: str
    created_at: datetime


class PropertyMemberResponse(BaseModel):
    id: UUID
    user_id: UUID
    email: str
    full_name: str
    is_active: bool
    role: Role
    department: str
    created_at: datetime


class PropertyMemberCreateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    password: str | None = Field(default=None, min_length=10, max_length=256)
    role: Role = Role.FRONT_DESK
    department: str = Field(default="front_desk", min_length=2, max_length=100)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return _normalize_email(v)


class PropertyMemberUpdateRequest(BaseModel):
    role: Role | None = None
    department: str | None = Field(default=None, min_length=2, max_length=100)
