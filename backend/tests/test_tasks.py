# backend/tests/api/test_tasks.py
from datetime import date, timedelta

import pytest
from httpx import AsyncClient

REGISTER = {
    "org_name": "Task Test Firm",
    "full_name": "Amaka Osei",
    "email": "amaka@tasktest.ng",
    "password": "TestPass123!",
}

TASK_PAYLOAD = {
    "title": "Review contract clause 14",
    "priority": "high",
}


async def setup(client: AsyncClient) -> tuple[str, str, str]:
    """Register, create client + matter. Return (token, client_id, matter_id)."""
    reg = await client.post("/auth/register", json=REGISTER)
    token = reg.json()["tokens"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    cl = await client.post("/clients/", json={"name": "Task Client"}, headers=headers)
    client_id = cl.json()["id"]

    m = await client.post(
        "/matters/",
        json={
            "title": "Test Matter",
            "matter_type": "advisory",
            "client_id": client_id,
        },
        headers=headers,
    )
    matter_id = m.json()["id"]

    return token, client_id, matter_id


async def _add_member(db_session, org_id: str, email: str) -> "uuid.UUID":
    """Directly create a second org member (bypasses the invite/accept email flow)."""
    from app.models.user import OrganisationMember, User

    user = User(email=email, full_name="Second Lawyer", is_active=True, is_verified=True)
    db_session.add(user)
    await db_session.flush()
    db_session.add(OrganisationMember(organisation_id=org_id, user_id=user.id))
    await db_session.commit()
    return user.id


# ─── Create ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_create_task(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    assert resp.status_code == 201
    body = resp.json()
    assert body["title"] == TASK_PAYLOAD["title"]
    assert body["status"] == "todo"
    assert body["priority"] == "high"
    assert body["is_deleted"] is False
    assert body["completed_at"] is None


@pytest.mark.asyncio
async def test_create_task_with_due_date(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}
    due = str(date.today() + timedelta(days=7))

    resp = await client.post(
        f"/matters/{matter_id}/tasks",
        json={
            **TASK_PAYLOAD,
            "due_date": due,
        },
        headers=headers,
    )
    assert resp.status_code == 201
    assert resp.json()["due_date"] == due


# ─── List ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_list_tasks(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    await client.post(f"/matters/{matter_id}/tasks", json={**TASK_PAYLOAD, "title": "Second task"}, headers=headers)

    resp = await client.get(f"/matters/{matter_id}/tasks", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["total"] == 2


@pytest.mark.asyncio
async def test_list_tasks_filter_by_status(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]
    await client.post(f"/matters/{matter_id}/tasks", json={**TASK_PAYLOAD, "title": "Other"}, headers=headers)

    # Mark first task done
    await client.patch(f"/matters/{matter_id}/tasks/{task_id}", json={"status": "done"}, headers=headers)

    resp = await client.get(f"/matters/{matter_id}/tasks?status=done", headers=headers)
    assert resp.json()["total"] == 1

    resp = await client.get(f"/matters/{matter_id}/tasks?status=todo", headers=headers)
    assert resp.json()["total"] == 1


# ─── Update ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_update_task_fields(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    resp = await client.patch(
        f"/matters/{matter_id}/tasks/{task_id}",
        json={
            "title": "Updated title",
            "priority": "low",
        },
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Updated title"
    assert resp.json()["priority"] == "low"


@pytest.mark.asyncio
async def test_complete_task_sets_timestamp(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    resp = await client.patch(f"/matters/{matter_id}/tasks/{task_id}", json={"status": "done"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "done"
    assert resp.json()["completed_at"] is not None


@pytest.mark.asyncio
async def test_complete_task_logs_activity(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    await client.patch(f"/matters/{matter_id}/tasks/{task_id}", json={"status": "done"}, headers=headers)

    activity = await client.get(f"/matters/{matter_id}/activity", headers=headers)
    event_types = [e["event_type"] for e in activity.json()["items"]]
    assert "task_completed" in event_types


# ─── Delete (soft) ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_soft_delete_task(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    resp = await client.delete(f"/matters/{matter_id}/tasks/{task_id}", headers=headers)
    assert resp.status_code == 204

    # Deleted task should not appear in list
    list_resp = await client.get(f"/matters/{matter_id}/tasks", headers=headers)
    assert list_resp.json()["total"] == 0


@pytest.mark.asyncio
async def test_delete_task_not_found(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}
    import uuid

    resp = await client.delete(f"/matters/{matter_id}/tasks/{uuid.uuid4()}", headers=headers)
    assert resp.status_code == 404


# ─── Overdue ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_overdue_tasks(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    past = str(date.today() - timedelta(days=3))
    future = str(date.today() + timedelta(days=3))

    # Create one overdue and one future task
    await client.post(
        f"/matters/{matter_id}/tasks",
        json={
            **TASK_PAYLOAD,
            "title": "Overdue task",
            "due_date": past,
        },
        headers=headers,
    )
    await client.post(
        f"/matters/{matter_id}/tasks",
        json={
            **TASK_PAYLOAD,
            "title": "Future task",
            "due_date": future,
        },
        headers=headers,
    )

    resp = await client.get("/tasks/overdue", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["items"][0]["title"] == "Overdue task"
    assert "matter_title" in body["items"][0]
    assert "matter_reference_no" in body["items"][0]


# ─── Board ────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_board_tasks_returns_all_tasks_with_matter_and_client_labels(client: AsyncClient):
    """
    Regression test for the kanban page's N+1 fan-out: it used to call
    GET /matters/{id}/tasks once per matter via Promise.all, which opened
    one DB connection per matter simultaneously and could exhaust the
    connection pool for orgs with enough matters. /tasks/board replaces
    that with one request.
    """
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)

    resp = await client.get("/tasks/board", headers=headers)
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 1
    task = items[0]
    assert task["title"] == TASK_PAYLOAD["title"]
    assert task["matter_id"] == matter_id
    assert task["matter_title"] == "Test Matter"
    assert task["client_name"] == "Task Client"


@pytest.mark.asyncio
async def test_board_tasks_excludes_archived_matters(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    await client.patch(f"/matters/{matter_id}/status", json={"status": "archived"}, headers=headers)

    resp = await client.get("/tasks/board", headers=headers)
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_completed_tasks_not_overdue(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    past = str(date.today() - timedelta(days=3))
    t = await client.post(
        f"/matters/{matter_id}/tasks",
        json={
            **TASK_PAYLOAD,
            "due_date": past,
        },
        headers=headers,
    )
    task_id = t.json()["id"]

    # Mark it done
    await client.patch(f"/matters/{matter_id}/tasks/{task_id}", json={"status": "done"}, headers=headers)

    resp = await client.get("/tasks/overdue", headers=headers)
    assert resp.json()["total"] == 0


@pytest.mark.asyncio
async def test_task_isolation(client: AsyncClient):
    """Tasks from org A must not appear in org B's overdue list."""
    token_a, _, matter_id = await setup(client)
    past = str(date.today() - timedelta(days=1))
    await client.post(
        f"/matters/{matter_id}/tasks",
        json={
            **TASK_PAYLOAD,
            "due_date": past,
        },
        headers={"Authorization": f"Bearer {token_a}"},
    )

    reg_b = await client.post(
        "/auth/register",
        json={
            **REGISTER,
            "email": "orgb@tasktest.ng",
            "org_name": "Org B Tasks",
        },
    )
    token_b = reg_b.json()["tokens"]["access_token"]

    resp = await client.get("/tasks/overdue", headers={"Authorization": f"Bearer {token_b}"})
    assert resp.json()["total"] == 0


# ─── Comments ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_add_task_comment(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    resp = await client.post(
        f"/matters/{matter_id}/tasks/{task_id}/comments",
        json={"body": "This is a test comment"},
        headers=headers,
    )
    assert resp.status_code == 201
    assert resp.json()["body"] == "This is a test comment"
    assert "author_name" in resp.json()


@pytest.mark.asyncio
async def test_list_task_comments(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    await client.post(f"/matters/{matter_id}/tasks/{task_id}/comments", json={"body": "Comment 1"}, headers=headers)
    await client.post(f"/matters/{matter_id}/tasks/{task_id}/comments", json={"body": "Comment 2"}, headers=headers)

    resp = await client.get(f"/matters/{matter_id}/tasks/{task_id}/comments", headers=headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 2


@pytest.mark.asyncio
async def test_delete_task_comment(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    c = await client.post(
        f"/matters/{matter_id}/tasks/{task_id}/comments", json={"body": "To be deleted"}, headers=headers
    )
    comment_id = c.json()["id"]

    resp = await client.delete(f"/matters/{matter_id}/tasks/{task_id}/comments/{comment_id}", headers=headers)
    assert resp.status_code == 204

    list_resp = await client.get(f"/matters/{matter_id}/tasks/{task_id}/comments", headers=headers)
    assert len(list_resp.json()) == 0


# ─── Watchers ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_add_task_watcher(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    # Get my own user ID
    me = await client.get("/auth/me", headers=headers)
    my_id = me.json()["id"]

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    resp = await client.post(
        f"/matters/{matter_id}/tasks/{task_id}/watchers",
        json={"user_id": my_id},
        headers=headers,
    )
    assert resp.status_code == 201
    assert resp.json()["user_id"] == my_id


@pytest.mark.asyncio
async def test_list_task_watchers(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    me = await client.get("/auth/me", headers=headers)
    my_id = me.json()["id"]

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    await client.post(f"/matters/{matter_id}/tasks/{task_id}/watchers", json={"user_id": my_id}, headers=headers)

    resp = await client.get(f"/matters/{matter_id}/tasks/{task_id}/watchers", headers=headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 1
    assert resp.json()[0]["user_id"] == my_id


@pytest.mark.asyncio
async def test_remove_task_watcher(client: AsyncClient):
    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}

    me = await client.get("/auth/me", headers=headers)
    my_id = me.json()["id"]

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]

    await client.post(f"/matters/{matter_id}/tasks/{task_id}/watchers", json={"user_id": my_id}, headers=headers)

    resp = await client.delete(f"/matters/{matter_id}/tasks/{task_id}/watchers/{my_id}", headers=headers)
    assert resp.status_code == 204

    list_resp = await client.get(f"/matters/{matter_id}/tasks/{task_id}/watchers", headers=headers)
    assert len(list_resp.json()) == 0


# ─── Task-assignment email notifications ───────────────────────────────────────


@pytest.mark.asyncio
async def test_task_assignment_sends_email_by_default(client: AsyncClient, db_session, mock_resend):
    from sqlalchemy import select

    from app.models.organisation import Organisation

    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}
    org = (await db_session.execute(select(Organisation))).scalar_one()
    second_user_id = await _add_member(db_session, str(org.id), "second@tasktest.ng")

    resp = await client.post(
        f"/matters/{matter_id}/tasks",
        json={**TASK_PAYLOAD, "assigned_to": str(second_user_id)},
        headers=headers,
    )
    assert resp.status_code == 201
    assert mock_resend.called
    assert mock_resend.call_args[0][0]["to"] == ["second@tasktest.ng"]


@pytest.mark.asyncio
async def test_task_assignment_respects_disabled_preference(client: AsyncClient, db_session, mock_resend):
    from sqlalchemy import select

    from app.models.organisation import Organisation
    from app.models.user import User

    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}
    org = (await db_session.execute(select(Organisation))).scalar_one()
    second_user_id = await _add_member(db_session, str(org.id), "third@tasktest.ng")

    user = (await db_session.execute(select(User).where(User.id == second_user_id))).scalar_one()
    user.notification_email_preferences = {"task_assigned": False}
    await db_session.commit()

    resp = await client.post(
        f"/matters/{matter_id}/tasks",
        json={**TASK_PAYLOAD, "assigned_to": str(second_user_id)},
        headers=headers,
    )
    assert resp.status_code == 201
    assert not mock_resend.called


@pytest.mark.asyncio
async def test_task_reassignment_via_update_notifies_new_assignee(client: AsyncClient, db_session, mock_resend):
    """
    Regression test: update_task's reassignment-notification check used to
    compare against task.assigned_to *after* it had already been mutated to
    the new value in the same loop, making the check permanently dead code
    (same bug class fixed in matter_service.py). Confirm the email actually
    fires on a genuine reassignment.
    """
    from sqlalchemy import select

    from app.models.organisation import Organisation

    token, _, matter_id = await setup(client)
    headers = {"Authorization": f"Bearer {token}"}
    org = (await db_session.execute(select(Organisation))).scalar_one()
    second_user_id = await _add_member(db_session, str(org.id), "reassign@tasktest.ng")

    t = await client.post(f"/matters/{matter_id}/tasks", json=TASK_PAYLOAD, headers=headers)
    task_id = t.json()["id"]
    mock_resend.reset_mock()

    resp = await client.patch(
        f"/matters/{matter_id}/tasks/{task_id}",
        json={"assigned_to": str(second_user_id)},
        headers=headers,
    )
    assert resp.status_code == 200
    assert mock_resend.called
    assert mock_resend.call_args[0][0]["to"] == ["reassign@tasktest.ng"]
