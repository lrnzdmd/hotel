from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import AuthContext, get_current_auth, require_csrf
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.core.security import (
    clear_csrf_cookie,
    clear_session_cookie,
    generate_csrf_token,
    generate_session_token,
    hash_password,
    hash_session_token,
    password_needs_rehash,
    session_expiry,
    set_csrf_cookie,
    set_session_cookie,
    verify_dummy_password,
    verify_password,
)
from app.models.enums import Role
from app.models.property import Membership
from app.models.session import UserSession
from app.models.user import User, utcnow
from app.schemas.auth import (
    AuthMeResponse,
    CsrfTokenResponse,
    LoginRequest,
    PropertySummary,
    UserMembershipResponse,
    UserSummary,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


async def _load_user_memberships(db: AsyncSession, user_id: object) -> list[UserMembershipResponse]:
    stmt = (
        select(Membership)
        .options(selectinload(Membership.hotel_property))
        .where(Membership.user_id == user_id)
    )
    result = await db.execute(stmt)
    memberships = sorted(
        result.scalars().all(),
        key=lambda m: (m.hotel_property.name.lower(), m.hotel_property.code),
    )
    return [
        UserMembershipResponse(
            membership_id=m.id,
            property=PropertySummary.model_validate(m.hotel_property),
            role=Role(m.role),
            department=m.department,
        )
        for m in memberships
    ]


@router.get("/csrf", response_model=CsrfTokenResponse, operation_id="getCsrfToken")
async def get_csrf_token(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CsrfTokenResponse:
    """Issue a signed HttpOnly CSRF cookie and return the token for X-CSRF-Token headers."""
    raw_session = request.cookies.get(settings.session_cookie_name)
    if raw_session:
        token_hash = hash_session_token(raw_session)
        result = await db.execute(
            select(UserSession).where(
                UserSession.token_hash == token_hash,
                UserSession.revoked_at.is_(None),
            )
        )
        session = result.scalar_one_or_none()
        now = datetime.now(UTC)
        if session is not None:
            exp = (
                session.expires_at.replace(tzinfo=UTC)
                if session.expires_at.tzinfo is None
                else session.expires_at.astimezone(UTC)
            )
            if exp > now:
                set_csrf_cookie(response, session.csrf_token, settings)
                return CsrfTokenResponse(csrf_token=session.csrf_token)

    csrf_token = generate_csrf_token(settings.session_secret)
    set_csrf_cookie(response, csrf_token, settings)
    return CsrfTokenResponse(csrf_token=csrf_token)


@router.post(
    "/login",
    response_model=AuthMeResponse,
    operation_id="login",
    dependencies=[Depends(require_csrf)],
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> AuthMeResponse:
    """Authenticate with email + password, creating an HttpOnly session cookie."""
    client_ip = _client_ip(request)
    ip_key = f"login:ip:{client_ip}"
    acct_key = f"login:acct:{client_ip}:{body.email}"

    ip_allowed, ip_retry = await rate_limiter.check_and_increment(
        ip_key,
        settings.login_ip_rate_limit_max_attempts,
        settings.login_rate_limit_window_seconds,
    )
    if not ip_allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait and try again.",
            headers={"Retry-After": str(ip_retry)},
        )

    acct_allowed, acct_retry = await rate_limiter.check_and_increment(
        acct_key,
        settings.login_rate_limit_max_attempts,
        settings.login_rate_limit_window_seconds,
    )
    if not acct_allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait and try again.",
            headers={"Retry-After": str(acct_retry)},
        )

    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        verify_dummy_password(body.password)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)

    await rate_limiter.reset(acct_key)

    raw_session_token = generate_session_token()
    new_csrf_token = generate_csrf_token(settings.session_secret)
    user_session = UserSession(
        user_id=user.id,
        token_hash=hash_session_token(raw_session_token),
        csrf_token=new_csrf_token,
        expires_at=session_expiry(settings.session_ttl_hours),
        ip_address=client_ip,
        user_agent=(request.headers.get("user-agent") or "")[:512] or None,
    )
    db.add(user_session)
    await db.commit()

    set_session_cookie(response, raw_session_token, settings)
    set_csrf_cookie(response, new_csrf_token, settings)

    memberships = await _load_user_memberships(db, user.id)
    return AuthMeResponse(
        user=UserSummary.model_validate(user),
        memberships=memberships,
        csrf_token=new_csrf_token,
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="logout",
)
async def logout(
    response: Response,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Revoke the current session and clear session/CSRF cookies."""
    auth.session.revoked_at = utcnow()
    await db.commit()

    clear_session_cookie(response, settings)
    clear_csrf_cookie(response, settings)


@router.get("/me", response_model=AuthMeResponse, operation_id="getCurrentUser")
async def get_me(
    response: Response,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthMeResponse:
    """Return the authenticated user, their property memberships, and session CSRF token."""
    set_csrf_cookie(response, auth.session.csrf_token, settings)
    memberships = await _load_user_memberships(db, auth.user.id)
    return AuthMeResponse(
        user=UserSummary.model_validate(auth.user),
        memberships=memberships,
        csrf_token=auth.session.csrf_token,
    )
