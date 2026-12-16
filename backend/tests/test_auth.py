from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.enums import Role
from app.models.property import Property
from app.models.session import UserSession
from tests.conftest import create_user_with_membership, login_client


async def test_login_requires_valid_csrf_token(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await create_user_with_membership(
        db_session,
        email="desk@aurora.it",
        full_name="Giulia Rossi",
    )

    # Missing CSRF cookie & header -> 403
    no_csrf = await client.post(
        "/api/auth/login",
        json={"email": "desk@aurora.it", "password": "HotelSecurePass123!"},
    )
    assert no_csrf.status_code == 403

    # Cookie present, wrong header -> 403
    csrf_resp = await client.get("/api/auth/csrf")
    assert csrf_resp.status_code == 200
    bad_header = await client.post(
        "/api/auth/login",
        json={"email": "desk@aurora.it", "password": "HotelSecurePass123!"},
        headers={"X-CSRF-Token": "forged.token"},
    )
    assert bad_header.status_code == 403


async def test_login_sets_httponly_cookies_and_rotates_csrf(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    aurora = Property(name="Grand Hotel Aurora", code="AURORA", star_rating=5)
    db_session.add(aurora)
    await db_session.commit()

    await create_user_with_membership(
        db_session,
        email="desk@aurora.it",
        full_name="Giulia Rossi",
        memberships=[(aurora, Role.FRONT_DESK, "front_desk")],
    )

    csrf_resp = await client.get("/api/auth/csrf")
    pre_csrf = csrf_resp.json()["csrf_token"]

    login_resp = await client.post(
        "/api/auth/login",
        json={"email": "DESK@AURORA.IT", "password": "HotelSecurePass123!"},
        headers={"X-CSRF-Token": pre_csrf},
    )
    assert login_resp.status_code == 200
    body = login_resp.json()
    assert body["user"]["email"] == "desk@aurora.it"
    assert len(body["memberships"]) == 1
    assert body["memberships"][0]["property"]["code"] == "AURORA"
    assert body["memberships"][0]["role"] == "front_desk"

    # CSRF must be rotated on login to prevent login-CSRF / session fixation
    session_csrf = body["csrf_token"]
    assert session_csrf != pre_csrf

    set_cookies = login_resp.headers.get_list("set-cookie")
    session_cookie_header = next(c for c in set_cookies if c.startswith("hotel_session="))
    assert "HttpOnly" in session_cookie_header
    assert "SameSite=lax" in session_cookie_header

    # Authenticated /me succeeds and returns same memberships
    me_resp = await client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["email"] == "desk@aurora.it"


async def test_logout_requires_csrf_and_revokes_session(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await create_user_with_membership(
        db_session,
        email="logout@aurora.it",
        full_name="Marco Bianchi",
    )

    csrf_token = await login_client(client, email="logout@aurora.it")

    # Logout without CSRF header -> 403
    no_csrf = await client.post("/api/auth/logout")
    assert no_csrf.status_code == 403

    # Capture session cookie before logout to verify server-side revocation
    old_session_cookie = client.cookies.get("hotel_session")
    assert old_session_cookie is not None

    # Logout with valid session-bound CSRF -> 204
    logout_resp = await client.post(
        "/api/auth/logout",
        headers={"X-CSRF-Token": csrf_token},
    )
    assert logout_resp.status_code == 204

    # Replaying revoked cookie must fail with 401
    client.cookies.set("hotel_session", old_session_cookie)
    me_after = await client.get("/api/auth/me")
    assert me_after.status_code == 401


async def test_inactive_user_and_expired_session_rejected(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await create_user_with_membership(
        db_session,
        email="inactive@aurora.it",
        full_name="Ex Staff",
        is_active=False,
    )
    await create_user_with_membership(
        db_session,
        email="active@aurora.it",
        full_name="Active Staff",
    )

    csrf_resp = await client.get("/api/auth/csrf")
    csrf = csrf_resp.json()["csrf_token"]

    inactive_resp = await client.post(
        "/api/auth/login",
        json={"email": "inactive@aurora.it", "password": "HotelSecurePass123!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert inactive_resp.status_code == 401

    unknown_resp = await client.post(
        "/api/auth/login",
        json={"email": "nobody@aurora.it", "password": "HotelSecurePass123!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert unknown_resp.status_code == 401

    # Log in active user, then expire their session in DB
    await login_client(client, email="active@aurora.it")
    result = await db_session.execute(select(UserSession))
    session = result.scalar_one()
    session.expires_at = datetime.now(UTC) - timedelta(minutes=5)
    await db_session.commit()

    expired_me = await client.get("/api/auth/me")
    assert expired_me.status_code == 401


async def test_login_rate_limiting_throttles_brute_force(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    await create_user_with_membership(
        db_session,
        email="victim@aurora.it",
        full_name="Victim User",
    )

    csrf_resp = await client.get("/api/auth/csrf")
    csrf = csrf_resp.json()["csrf_token"]

    for _ in range(test_settings.login_rate_limit_max_attempts):
        resp = await client.post(
            "/api/auth/login",
            json={"email": "victim@aurora.it", "password": "WrongPassword999!"},
            headers={"X-CSRF-Token": csrf},
        )
        assert resp.status_code == 401

    throttled = await client.post(
        "/api/auth/login",
        json={"email": "victim@aurora.it", "password": "HotelSecurePass123!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert throttled.status_code == 429
    assert int(throttled.headers["retry-after"]) >= 1


def test_production_settings_enable_secure_cookies() -> None:
    prod = Settings(app_env="production", session_secret="prod-secret-value-at-least-32-chars")
    dev = Settings(app_env="development", session_secret="dev-secret-value-at-least-32-chars")
    assert prod.cookie_secure is True
    assert dev.cookie_secure is False
    prod.validate_production_safety()

    weak_prod = Settings(
        app_env="production", session_secret="dev-insecure-change-me-in-production"
    )
    try:
        weak_prod.validate_production_safety()
    except RuntimeError as exc:
        assert "SESSION_SECRET" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError for default production SESSION_SECRET")
