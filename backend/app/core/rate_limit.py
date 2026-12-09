# backend/app/core/rate_limit.py
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.core.config import settings


def get_client_ip(request: Request) -> str:
    """Render sits behind a proxy — trust the first X-Forwarded-For hop
    rather than slowapi's default request.client.host (which would just
    see the proxy's own address)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return get_remote_address(request)


# Redis-backed when REDIS_URL is set, so limits are shared across instances
# and survive restarts. Without Redis (single Render instance) limits are kept
# in memory, which is correct for one instance and resets on deploy.
limiter = Limiter(
    key_func=get_client_ip,
    storage_uri=settings.redis_url if settings.is_redis_configured else "memory://",
    enabled=settings.rate_limit_enabled,
)


# ─── Per-account limits ──────────────────────────────────────────────────────
#
# The per-IP limits above key on the first X-Forwarded-For hop, which a client
# can set to anything, so on their own they don't stop password or MFA-code
# guessing against one account. These limits key on the account instead
# (hashed, so emails never sit in the limiter's storage), so rotating IPs or
# spoofing the header doesn't help. They count failures only, so a user who
# signs in normally is never affected.

ACCOUNT_LOGIN_FAILURES = "10/15minutes"
ACCOUNT_MFA_FAILURES = "5/5minutes"
ACCOUNT_RESET_REQUESTS = "3/hour"


def _account_key(identifier: str) -> str:
    import hashlib

    return hashlib.sha256(identifier.strip().lower().encode()).hexdigest()


def account_is_locked(scope: str, identifier: str, limit: str) -> bool:
    """True when `identifier` has used up `limit` in `scope`."""
    from limits import parse

    if not limiter.enabled:
        return False
    return not limiter._limiter.test(parse(limit), scope, _account_key(identifier))


def record_account_attempt(scope: str, identifier: str, limit: str) -> None:
    from limits import parse

    if limiter.enabled:
        limiter._limiter.hit(parse(limit), scope, _account_key(identifier))


def raise_if_account_locked(scope: str, identifier: str, limit: str) -> None:
    from fastapi import HTTPException, status

    if account_is_locked(scope, identifier, limit):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts for this account. Please wait a few minutes and try again.",
        )
