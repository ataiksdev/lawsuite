from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from cryptography.fernet import Fernet
from fastapi import Request, Response
from jwt import PyJWTError as JWTError
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
fernet = Fernet(settings.encryption_key.encode())


# ─── Passwords ───────────────────────────────────────────────────────────────


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ─── JWT ─────────────────────────────────────────────────────────────────────


def create_access_token(subject: str, org_id: str, role: str, token_version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": subject,
        "org_id": org_id,
        "role": role,
        "type": "access",
        "tv": token_version,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_refresh_token(subject: str, org_id: str, token_version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    payload = {
        "sub": subject,
        "org_id": org_id,
        "type": "refresh",
        "tv": token_version,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    except JWTError as e:
        raise ValueError(f"Invalid token: {e}") from e


# ─── Refresh-token cookie ──────────────────────────────────────────────────
#
# Same-origin only: the frontend proxies /api/* to this backend (see
# frontend/vercel.json), so the browser only ever talks to its own origin —
# no Domain attribute (an explicit one naming this backend's own host would
# be rejected as a mismatch against the origin the browser actually used),
# SameSite=Lax is enough (classic cross-site CSRF already can't carry a Lax
# cookie on a state-changing POST), Path=/ since this backend has no
# visibility into the /api prefix Vercel strips before forwarding.


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=True,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
        path="/",
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie("refresh_token", path="/")


def is_native_client(request: Request) -> bool:
    """True for a caller that is not a web page, such as the desktop app's
    cloud sync (Node/Electron main-process fetch), which has no cookie jar
    and so needs its refresh token in the JSON body instead.

    Browsers always send an Origin header on a POST, and page scripts can't
    remove it (it's a forbidden header), so a request without one can't come
    from JavaScript running in a page. That keeps the point of the httpOnly
    cookie: script injected into the web app still never sees a refresh
    token. The web app's /api proxy (vercel.json / next.config.ts) passes the
    browser's Origin through, so web logins keep the cookie-only behaviour.
    """
    return not request.headers.get("origin")


# ─── Encryption (for OAuth tokens at rest) ───────────────────────────────────


def encrypt(value: str) -> str:
    return fernet.encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return fernet.decrypt(value.encode()).decode()


# ─── One-time tokens (password reset, invites) ──────────────────────────────


def hash_token(token: str) -> str:
    """Store only a SHA-256 of emailed one-time tokens, so a database leak
    doesn't hand out working reset or invite links. The tokens are 256-bit
    random values, so a fast unsalted hash is enough."""
    import hashlib

    return hashlib.sha256(token.encode()).hexdigest()


def token_lookup_values(token: str) -> tuple[str, ...]:
    """Values to match a stored token against: its hash, plus the raw token
    for links emailed before tokens were hashed (drop after 2027-01-15,
    when every such link has expired). Old raw tokens are 43-character
    url-safe strings; a 64-character hex value can only be a stored hash,
    which must never work as a token itself."""
    import re

    if re.fullmatch(r"[0-9a-f]{64}", token):
        return (hash_token(token),)
    return hash_token(token), token
