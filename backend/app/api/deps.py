from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import (
    UNSAFE_HTTP_METHODS,
    hash_session_token,
    verify_csrf_tokens,
)
from app.models.enums import Role, allowed_min_roles, has_min_role
from app.models.property import Membership, Property
from app.models.session import UserSession
from app.models.user import User


@dataclass(frozen=True, slots=True)
class AuthContext:
    user: User
    session: UserSession


@dataclass(frozen=True, slots=True)
class PropertyContext:
    user: User
    session: UserSession
    hotel_property: Property
    membership: Membership

    @property
    def role(self) -> Role:
        return self.membership.role_enum

    @property
    def property_id(self) -> UUID:
        return self.hotel_property.id

    def allowed_roles(self) -> tuple[Role, ...]:
        return allowed_min_roles(self.role)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def require_csrf(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Enforce signed double-submit CSRF cookie + X-CSRF-Token header on unsafe methods."""
    if request.method not in UNSAFE_HTTP_METHODS:
        return

    cookie_token = request.cookies.get(settings.csrf_cookie_name)
    header_token = request.headers.get("X-CSRF-Token")
    if not verify_csrf_tokens(
        cookie_token=cookie_token,
        header_token=header_token,
        secret=settings.session_secret,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing CSRF token",
        )


async def get_current_auth(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthContext:
    """Authenticate the current user from the HttpOnly session cookie.

    Also enforces session-bound CSRF validation on all unsafe HTTP methods.
    """
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    token_hash = hash_session_token(raw_token)
    stmt = (
        select(UserSession)
        .options(selectinload(UserSession.user))
        .where(
            UserSession.token_hash == token_hash,
            UserSession.revoked_at.is_(None),
        )
    )
    result = await db.execute(stmt)
    session = result.scalar_one_or_none()

    now = datetime.now(UTC)
    if (
        session is None
        or _as_utc(session.expires_at) <= now
        or session.user is None
        or not session.user.is_active
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or invalid",
        )

    if request.method in UNSAFE_HTTP_METHODS:
        cookie_token = request.cookies.get(settings.csrf_cookie_name)
        header_token = request.headers.get("X-CSRF-Token")
        if not verify_csrf_tokens(
            cookie_token=cookie_token,
            header_token=header_token,
            secret=settings.session_secret,
            bound_session_token=session.csrf_token,
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid or missing CSRF token",
            )

    return AuthContext(user=session.user, session=session)


async def get_property_context(
    property_id: UUID,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PropertyContext:
    """Resolve authenticated user's membership for `property_id`.

    Cross-property requests ALWAYS raise 404 Not Found (never 403) to prevent ID enumeration.
    """
    stmt = (
        select(Membership)
        .options(selectinload(Membership.hotel_property))
        .where(
            Membership.user_id == auth.user.id,
            Membership.property_id == property_id,
        )
    )
    result = await db.execute(stmt)
    membership = result.scalar_one_or_none()

    if membership is None or membership.hotel_property is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Property not found",
        )

    return PropertyContext(
        user=auth.user,
        session=auth.session,
        hotel_property=membership.hotel_property,
        membership=membership,
    )


def require_property_role(
    min_role: Role,
    *,
    hide_as_not_found: bool = False,
) -> Callable[..., Coroutine[Any, Any, PropertyContext]]:
    """Dependency factory enforcing both property isolation (404) and minimum role."""

    async def _dependency(
        ctx: Annotated[PropertyContext, Depends(get_property_context)],
    ) -> PropertyContext:
        if not has_min_role(ctx.role, min_role):
            if hide_as_not_found:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Resource not found",
                )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions",
            )
        return ctx

    return _dependency
