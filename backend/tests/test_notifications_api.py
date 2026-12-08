"""Notifications API: list, unread count, mark read, read all, delete, SSE auth."""

import uuid

from httpx import AsyncClient

from app.services.notification_service import NotificationService
from tests.helpers import register_firm


async def _seed(db_session, firm: dict, n: int = 2) -> list[str]:
    service = NotificationService(db_session)
    ids = []
    for i in range(n):
        notif = await service.create(
            user_id=uuid.UUID(firm["user_id"]),
            org_id=uuid.UUID(firm["org_id"]),
            type="task_assigned",
            title=f"Task {i}",
            message="You have a new task",
            link="/tasks",
        )
        ids.append(str(notif.id))
    await db_session.commit()
    return ids


async def test_list_and_unread_count(client: AsyncClient, db_session):
    firm = await register_firm(client)
    await _seed(db_session, firm, 3)

    listed = await client.get("/notifications", headers=firm["headers"])
    assert listed.status_code == 200
    assert len(listed.json()) == 3
    assert all(n["is_read"] is False for n in listed.json())

    count = await client.get("/notifications/unread-count", headers=firm["headers"])
    assert count.json() == {"count": 3}


async def test_mark_one_read_then_all_read(client: AsyncClient, db_session):
    firm = await register_firm(client)
    ids = await _seed(db_session, firm, 3)

    one = await client.patch(f"/notifications/{ids[0]}/read", headers=firm["headers"])
    assert one.status_code == 200
    assert one.json()["is_read"] is True
    assert (await client.get("/notifications/unread-count", headers=firm["headers"])).json()["count"] == 2

    unread = await client.get("/notifications", params={"unread_only": True}, headers=firm["headers"])
    assert len(unread.json()) == 2

    all_read = await client.post("/notifications/read-all", headers=firm["headers"])
    assert all_read.json()["marked_read"] == 2
    assert (await client.get("/notifications/unread-count", headers=firm["headers"])).json()["count"] == 0


async def test_mark_read_unknown_is_404(client: AsyncClient):
    firm = await register_firm(client)
    resp = await client.patch(f"/notifications/{uuid.uuid4()}/read", headers=firm["headers"])
    assert resp.status_code == 404


async def test_delete_notification(client: AsyncClient, db_session):
    firm = await register_firm(client)
    ids = await _seed(db_session, firm, 2)
    resp = await client.delete(f"/notifications/{ids[0]}", headers=firm["headers"])
    assert resp.status_code == 204
    remaining = await client.get("/notifications", headers=firm["headers"])
    assert [n["id"] for n in remaining.json()] == [ids[1]]


async def test_other_users_notifications_are_untouchable(client: AsyncClient, db_session):
    owner = await register_firm(client, "owner")
    other = await register_firm(client, "other")
    ids = await _seed(db_session, owner, 1)

    assert (await client.get("/notifications", headers=other["headers"])).json() == []
    assert (await client.patch(f"/notifications/{ids[0]}/read", headers=other["headers"])).status_code == 404
    await client.delete(f"/notifications/{ids[0]}", headers=other["headers"])
    assert len((await client.get("/notifications", headers=owner["headers"])).json()) == 1


async def test_stream_ticket_is_issued(client: AsyncClient):
    firm = await register_firm(client)
    resp = await client.post("/notifications/stream-ticket", headers=firm["headers"])
    assert resp.status_code == 200
    assert resp.json()["ticket"]
    assert resp.json()["expires_in"] > 0


async def test_stream_rejects_missing_or_bad_ticket(client: AsyncClient):
    assert (await client.get("/notifications/stream")).status_code == 401
    assert (await client.get("/notifications/stream", params={"ticket": "not-a-ticket"})).status_code == 401


async def test_stream_rejects_access_token_in_query(client: AsyncClient):
    """The long-lived access token must not be accepted in a URL (it would end up in logs)."""
    firm = await register_firm(client)
    resp = await client.get("/notifications/stream", params={"token": firm["token"]})
    assert resp.status_code == 401


def test_stream_does_not_hold_a_database_connection():
    """Regression: the SSE stream used to take `db: DB`, which pins a pooled
    connection for as long as the browser tab is open. Enough open tabs
    exhausted the pool and every other request failed with 500s."""
    import inspect
    import typing

    from app.api.notifications import notification_stream
    from app.core.database import get_db

    for param in inspect.signature(notification_stream).parameters.values():
        for meta in typing.get_args(param.annotation)[1:]:
            assert getattr(meta, "dependency", None) is not get_db, f"{param.name} pins a DB connection"
