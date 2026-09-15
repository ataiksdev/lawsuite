# backend/app/services/stream_ticket_service.py
"""
Short-lived, single-use tickets for the notifications SSE stream.

EventSource can't send an Authorization header, so the old approach put the
real access token in the URL (?token=...), which lands in server/proxy
access logs and browser history. Instead the frontend exchanges its access
token for a ticket via POST /notifications/stream-ticket, then opens the
EventSource with ?ticket=... — a value that's useless once redeemed (or
after 30s) even if it leaks somewhere.
"""
import secrets
import uuid

import redis.asyncio as redis

from app.core.config import settings

_redis: redis.Redis | None = None


def _client() -> redis.Redis:
    global _redis
    if _redis is None:
        _redis = redis.from_url(settings.redis_url, decode_responses=True)
    return _redis


def _key(ticket: str) -> str:
    return f"stream_ticket:{ticket}"


async def mint_ticket(user_id: uuid.UUID, org_id: uuid.UUID, role: str) -> str:
    ticket = secrets.token_urlsafe(32)
    await _client().set(
        _key(ticket),
        f"{user_id}:{org_id}:{role}",
        ex=settings.stream_ticket_ttl_seconds,
    )
    return ticket


async def consume_ticket(ticket: str) -> dict[str, str] | None:
    """Atomically fetch-and-delete — a ticket is valid for exactly one connection."""
    value = await _client().getdel(_key(ticket))
    if not value:
        return None
    user_id, org_id, role = value.split(":", 2)
    return {"user_id": user_id, "org_id": org_id, "role": role}
