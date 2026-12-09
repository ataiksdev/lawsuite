# backend/tests/api/test_webhooks.py
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, PropertyMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.organisation import Organisation

REGISTER = {
    "org_name": "Webhook Test Firm",
    "full_name": "Chidi Okafor",
    "email": "chidi@webhooktest.ng",
    "password": "TestPass123!",
}


@pytest.fixture(autouse=True)
def redis_configured():
    """These tests check the Celery hand-off; the no-Redis path has its own test below."""
    from app.core.config import Settings

    with patch.object(Settings, "is_redis_configured", new_callable=PropertyMock, return_value=True):
        yield


async def _seed_org_with_channel(client: AsyncClient, db_session, token: str | None = "chan-secret") -> Organisation:
    await client.post("/auth/register", json=REGISTER)
    result = await db_session.execute(select(Organisation))
    org = result.scalar_one()
    org.drive_webhook_channel_id = "chan-123"
    org.drive_webhook_token = token
    await db_session.commit()
    return org


def _webhooks_use_test_db(db_session):
    """
    The webhook handler opens its own AsyncSessionLocal() (it must work from
    a BackgroundTask, not the request-scoped `get_db` dependency the `client`
    fixture overrides) — point it at this test's isolated session instead of
    the real configured database. Same pattern as test_billing.py's Paystack
    webhook tests.
    """

    @asynccontextmanager
    async def override_session_local():
        yield db_session

    return patch("app.api.webhooks.AsyncSessionLocal", side_effect=override_session_local)


@pytest.mark.asyncio
async def test_drive_webhook_sync_ping_is_always_accepted(client: AsyncClient):
    """The initial 'sync' ping has no resource_state=change, so it's accepted
    unconditionally — nothing to verify yet."""
    resp = await client.post(
        "/webhooks/google-drive",
        headers={"x-goog-resource-state": "sync"},
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_drive_webhook_rejects_wrong_channel_token(client: AsyncClient, db_session):
    await _seed_org_with_channel(client, db_session, token="the-real-secret")

    with _webhooks_use_test_db(db_session), patch("app.workers.tasks.process_drive_change") as mock_task:
        resp = await client.post(
            "/webhooks/google-drive",
            headers={
                "x-goog-resource-state": "change",
                "x-goog-channel-id": "chan-123",
                "x-goog-channel-token": "an-attackers-guess",
                "x-goog-resource-id": "file-1",
            },
        )
    assert resp.status_code == 403
    mock_task.delay.assert_not_called()


@pytest.mark.asyncio
async def test_drive_webhook_rejects_unknown_channel_id(client: AsyncClient, db_session):
    with _webhooks_use_test_db(db_session), patch("app.workers.tasks.process_drive_change") as mock_task:
        resp = await client.post(
            "/webhooks/google-drive",
            headers={
                "x-goog-resource-state": "change",
                "x-goog-channel-id": "no-such-channel",
                "x-goog-channel-token": "whatever",
                "x-goog-resource-id": "file-1",
            },
        )
    assert resp.status_code == 403
    mock_task.delay.assert_not_called()


@pytest.mark.asyncio
async def test_drive_webhook_accepts_matching_channel_token(client: AsyncClient, db_session):
    org = await _seed_org_with_channel(client, db_session, token="the-real-secret")

    with _webhooks_use_test_db(db_session), patch("app.workers.tasks.process_drive_change") as mock_task:
        resp = await client.post(
            "/webhooks/google-drive",
            headers={
                "x-goog-resource-state": "change",
                "x-goog-channel-id": "chan-123",
                "x-goog-channel-token": "the-real-secret",
                "x-goog-resource-id": "file-1",
            },
        )
    assert resp.status_code == 200
    mock_task.delay.assert_called_once_with(file_id="file-1", org_id=str(org.id))


@pytest.mark.asyncio
async def test_drive_webhook_accepts_legacy_channel_with_no_stored_token(client: AsyncClient, db_session):
    """Channels registered before this check shipped have no token on
    record yet — must not break until they renew."""
    org = await _seed_org_with_channel(client, db_session, token=None)

    with _webhooks_use_test_db(db_session), patch("app.workers.tasks.process_drive_change") as mock_task:
        resp = await client.post(
            "/webhooks/google-drive",
            headers={
                "x-goog-resource-state": "change",
                "x-goog-channel-id": "chan-123",
                "x-goog-channel-token": "anything-or-nothing",
                "x-goog-resource-id": "file-1",
            },
        )
    assert resp.status_code == 200
    mock_task.delay.assert_called_once_with(file_id="file-1", org_id=str(org.id))


@pytest.mark.asyncio
async def test_drive_change_is_processed_in_process_without_redis(client: AsyncClient, db_session):
    """Staging and production have no Celery broker, so the change is handled by the API itself."""
    import asyncio

    from app.core.config import Settings

    org = await _seed_org_with_channel(client, db_session, token="the-real-secret")

    with (
        _webhooks_use_test_db(db_session),
        patch.object(Settings, "is_redis_configured", new_callable=PropertyMock, return_value=False),
        patch("app.workers.tasks.process_drive_change") as celery_task,
        patch("app.workers.tasks._process_drive_change", new=AsyncMock()) as in_process,
    ):
        resp = await client.post(
            "/webhooks/google-drive",
            headers={
                "x-goog-resource-state": "change",
                "x-goog-channel-id": "chan-123",
                "x-goog-channel-token": "the-real-secret",
                "x-goog-resource-id": "file-1",
            },
        )
        await asyncio.sleep(0)
    assert resp.status_code == 200
    celery_task.delay.assert_not_called()
    in_process.assert_awaited_once_with(file_id="file-1", org_id=str(org.id), task=None)
