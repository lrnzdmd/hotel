import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Response

from app.core.config import Settings

_password_hasher = PasswordHasher()
# Precomputed dummy Argon2id hash so unknown-email login attempts still incur full hashing cost.
_DUMMY_PASSWORD_HASH = _password_hasher.hash("dummy-timing-equalization-password-never-used")

UNSAFE_HTTP_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def hash_password(plain_password: str) -> str:
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy_password(plain_password: str) -> None:
    """Run Argon2id verification against a dummy hash to prevent user enumeration via timing."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)


def password_needs_rehash(password_hash: str) -> bool:
    return _password_hasher.check_needs_rehash(password_hash)


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def session_expiry(ttl_hours: int) -> datetime:
    return datetime.now(UTC) + timedelta(hours=ttl_hours)


def _sign_csrf_nonce(nonce: str, secret: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        f"csrf:{nonce}".encode(),
        hashlib.sha256,
    ).hexdigest()


def generate_csrf_token(secret: str) -> str:
    nonce = secrets.token_urlsafe(24)
    signature = _sign_csrf_nonce(nonce, secret)
    return f"{nonce}.{signature}"


def verify_csrf_token_signature(token: str, secret: str) -> bool:
    parts = token.split(".")
    if len(parts) != 2:
        return False
    nonce, signature = parts
    if not nonce or not signature:
        return False
    expected = _sign_csrf_nonce(nonce, secret)
    return hmac.compare_digest(signature, expected)


def verify_csrf_tokens(
    *,
    cookie_token: str | None,
    header_token: str | None,
    secret: str,
    bound_session_token: str | None = None,
) -> bool:
    if not cookie_token or not header_token:
        return False
    if not verify_csrf_token_signature(cookie_token, secret):
        return False
    if not hmac.compare_digest(cookie_token, header_token):
        return False
    return not (
        bound_session_token is not None
        and not hmac.compare_digest(cookie_token, bound_session_token)
    )


def set_session_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def set_csrf_cookie(response: Response, csrf_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_csrf_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
