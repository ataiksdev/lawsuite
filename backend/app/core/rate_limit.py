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


# Redis-backed so limits are shared across instances/restarts rather than
# reset on every deploy (Redis is already a required dependency — the
# Celery broker — so this adds no new infra).
limiter = Limiter(
    key_func=get_client_ip,
    storage_uri=settings.redis_url,
    enabled=settings.rate_limit_enabled,
)
