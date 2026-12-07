import uuid

import pytest

from app.core.config import settings
from app.services import stream_ticket_service


@pytest.mark.asyncio
async def test_memory_ticket_is_single_use_without_redis(monkeypatch):
    monkeypatch.setattr(type(settings), "is_redis_configured", property(lambda self: False))
    user_id, org_id = uuid.uuid4(), uuid.uuid4()

    ticket = await stream_ticket_service.mint_ticket(user_id, org_id, "admin")

    assert await stream_ticket_service.consume_ticket(ticket) == {
        "user_id": str(user_id),
        "org_id": str(org_id),
        "role": "admin",
    }
    assert await stream_ticket_service.consume_ticket(ticket) is None


@pytest.mark.asyncio
async def test_memory_ticket_expires(monkeypatch):
    monkeypatch.setattr(type(settings), "is_redis_configured", property(lambda self: False))
    monkeypatch.setattr(settings, "stream_ticket_ttl_seconds", 0)

    ticket = await stream_ticket_service.mint_ticket(uuid.uuid4(), uuid.uuid4(), "member")

    assert await stream_ticket_service.consume_ticket(ticket) is None
