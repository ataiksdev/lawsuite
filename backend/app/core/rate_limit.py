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
