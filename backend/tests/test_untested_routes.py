"""Routes that had no test before the Dec 2026 test review.

Covers: platform-admin org detail, subscription, feature flags and trial
extension; calendar event update, delete and unsync; fee arrangement update;
invoice line-item delete; task board and overdue list; task document links;
Drive folder linking and file listing; firm templates.
"""

from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.core.deps import get_google_credentials
from app.main import app as main_app
from tests.helpers import create_client_and_matter, register_firm


@pytest.fixture
def fake_google():
    """Pretend Google Workspace is connected (no real credentials)."""

    async def _creds():
        return MagicMock(name="GoogleCredentials")

    main_app.dependency_overrides[get_google_credentials] = _creds
    yield
    main_app.dependency_overrides.pop(get_google_credentials, None)


# ─── Platform admin ──────────────────────────────────────────────────────────


async def test_platform_admin_org_detail_subscription_features_and_trial(client: AsyncClient):
    admin = await register_firm(client, "platform")
    target = await register_firm(client, "target")
    org = target["org_id"]
    h = admin["headers"]

    with patch.object(settings, "platform_admin_org_id", admin["org_id"]):
        detail = await client.get(f"/admin/organisations/{org}", headers=h)
        assert detail.status_code == 200
        assert detail.json()["id"] == org
        assert detail.json()["usage"]["member_count"] == 1
        assert detail.json()["members"][0]["email"] == target["email"]

        sub = await client.get(f"/admin/organisations/{org}/subscription", headers=h)
        assert sub.status_code == 200

        flags = await client.patch(
            f"/admin/organisations/{org}/features", json={"flags": {"drive_integration": True}}, headers=h
        )
        assert flags.status_code == 200
        assert flags.json()["effective_features"]["drive_integration"] is True

        trial = await client.post(f"/admin/organisations/{org}/extend-trial", json={"days": 14}, headers=h)
        assert trial.status_code == 200
        ends = datetime.fromisoformat(trial.json()["trial_ends_at"])
        assert ends > datetime.now(timezone.utc) + timedelta(days=13)

        too_long = await client.post(f"/admin/organisations/{org}/extend-trial", json={"days": 400}, headers=h)
        assert too_long.status_code == 422


async def test_platform_admin_routes_refuse_ordinary_firm_admins(client: AsyncClient):
    platform = await register_firm(client, "platform")
    ordinary = await register_firm(client, "ordinary")
    org = platform["org_id"]
    with patch.object(settings, "platform_admin_org_id", platform["org_id"]):
        for method, path, body in [
            ("get", f"/admin/organisations/{org}", None),
            ("get", f"/admin/organisations/{org}/subscription", None),
            ("patch", f"/admin/organisations/{org}/features", {"flags": {}}),
            ("post", f"/admin/organisations/{org}/extend-trial", {"days": 30}),
        ]:
            kwargs = {"headers": ordinary["headers"]}
            if body is not None:
                kwargs["json"] = body
            resp = await getattr(client, method)(path, **kwargs)
            assert resp.status_code == 403, path


# ─── Calendar ────────────────────────────────────────────────────────────────


async def _event(client: AsyncClient, headers: dict, matter_id: str) -> dict:
    starts = datetime.now(timezone.utc) + timedelta(days=2)
    resp = await client.post(
        f"/calendar/matters/{matter_id}/events",
        json={"title": "Court mention", "event_type": "court_date", "starts_at": starts.isoformat()},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_update_and_delete_calendar_event(client: AsyncClient):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"])
    event = await _event(client, firm["headers"], matter_id)
    url = f"/calendar/matters/{matter_id}/events/{event['id']}"

    updated = await client.patch(url, json={"title": "Hearing adjourned"}, headers=firm["headers"])
    assert updated.status_code == 200
    assert updated.json()["title"] == "Hearing adjourned"

    deleted = await client.delete(url, headers=firm["headers"])
    assert deleted.status_code == 204
    assert (await client.patch(url, json={"title": "Gone"}, headers=firm["headers"])).status_code == 404


async def test_calendar_event_of_another_firm_cannot_be_changed(client: AsyncClient):
    owner = await register_firm(client, "owner")
    other = await register_firm(client, "other")
    _, matter_id = await create_client_and_matter(client, owner["headers"])
    event = await _event(client, owner["headers"], matter_id)
    url = f"/calendar/matters/{matter_id}/events/{event['id']}"

    assert (await client.patch(url, json={"title": "Hijacked"}, headers=other["headers"])).status_code == 404
    assert (await client.delete(url, headers=other["headers"])).status_code == 404


async def test_unsync_calendar_event_from_google(client: AsyncClient, fake_google):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"])
    event = await _event(client, firm["headers"], matter_id)
    base = f"/calendar/matters/{matter_id}/events/{event['id']}/sync"

    with (
        patch(
            "app.services.google_calendar_service.GoogleCalendarService.push_event",
            new=AsyncMock(return_value={"id": "g-1", "htmlLink": "https://calendar.google.com/e/1"}),
        ),
        patch(
            "app.services.google_calendar_service.GoogleCalendarService.delete_remote_event", new=AsyncMock()
        ) as remote_delete,
    ):
        assert (await client.post(base, headers=firm["headers"])).status_code == 200
        unsynced = await client.delete(base, headers=firm["headers"])

    assert unsynced.status_code == 200
    assert unsynced.json()["google_event_id"] is None
    assert unsynced.json()["google_sync_status"] == "never_synced"
    remote_delete.assert_awaited_once_with("g-1")


# ─── Fee arrangements and invoices ───────────────────────────────────────────


async def test_update_fee_arrangement(client: AsyncClient):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"])
    created = await client.post(
        f"/matters/{matter_id}/fee-arrangements",
        json={"type": "fixed", "params": {"amount_kobo": 50_000_000}},
        headers=firm["headers"],
    )
    fee_id = created.json()["id"]

    resp = await client.patch(
        f"/matters/{matter_id}/fee-arrangements/{fee_id}",
        json={"params": {"amount_kobo": 75_000_000}},
        headers=firm["headers"],
    )
    assert resp.status_code == 200
    assert resp.json()["params"] == {"amount_kobo": 75_000_000}


async def test_delete_invoice_line_item_recomputes_totals(client: AsyncClient):
    firm = await register_firm(client)
    client_id, matter_id = await create_client_and_matter(client, firm["headers"])
    item = {"kind": "professional_fee", "unit_amount_kobo": 1_000_000, "matter_id": matter_id}
    draft = await client.post(
        "/invoices",
        json={
            "client_id": client_id,
            "line_items": [{**item, "description": "Fee A"}, {**item, "description": "Fee B"}],
        },
        headers=firm["headers"],
    )
    assert draft.status_code == 201, draft.text
    invoice = draft.json()
    before = invoice["total_kobo"]
    line_id = invoice["line_items"][0]["id"]

    resp = await client.delete(f"/invoices/{invoice['id']}/line-items/{line_id}", headers=firm["headers"])
    assert resp.status_code == 200
    assert len(resp.json()["line_items"]) == 1
    assert resp.json()["total_kobo"] < before


# ─── Tasks: board, overdue, document links ───────────────────────────────────


async def test_task_board_and_overdue_list(client: AsyncClient):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"])
    yesterday = str(date.today() - timedelta(days=1))
    await client.post(
        f"/matters/{matter_id}/tasks", json={"title": "Late filing", "due_date": yesterday}, headers=firm["headers"]
    )
    await client.post(f"/matters/{matter_id}/tasks", json={"title": "Later work"}, headers=firm["headers"])

    board = await client.get("/tasks/board", headers=firm["headers"])
    assert board.status_code == 200
    assert {t["title"] for t in board.json()} == {"Late filing", "Later work"}

    overdue = await client.get("/tasks/overdue", headers=firm["headers"])
    assert overdue.status_code == 200
    assert [t["title"] for t in overdue.json()["items"]] == ["Late filing"]

    other = await register_firm(client, "other")
    assert (await client.get("/tasks/board", headers=other["headers"])).json() == []
    assert (await client.get("/tasks/overdue", headers=other["headers"])).json()["total"] == 0


async def test_list_task_document_links(client: AsyncClient):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"])
    task = await client.post(f"/matters/{matter_id}/tasks", json={"title": "Draft"}, headers=firm["headers"])
    doc = await client.post(
        f"/matters/{matter_id}/documents",
        json={"name": "Brief", "drive_file_id": "file-1", "drive_url": "https://docs.google.com/document/d/file-1"},
        headers=firm["headers"],
    )
    base = f"/matters/{matter_id}/tasks/{task.json()['id']}/document-links"
    await client.post(base, json={"document_id": doc.json()["id"]}, headers=firm["headers"])

    resp = await client.get(base, headers=firm["headers"])
    assert resp.status_code == 200
    assert [d["name"] for d in resp.json()] == ["Brief"]

    other = await register_firm(client, "other")
    foreign = await client.get(base, headers=other["headers"])
    assert foreign.status_code == 200
    assert foreign.json() == []


# ─── Google Drive and templates ──────────────────────────────────────────────


def _drive_mock(files: list[dict]):
    drive = MagicMock()
    drive.client.files.return_value.get.return_value.execute.return_value = {
        "id": "folder-1",
        "name": "Matter folder",
        "mimeType": "application/vnd.google-apps.folder",
        "webViewLink": "https://drive.google.com/drive/folders/folder-1",
    }
    drive.list_files = AsyncMock(return_value=files)
    return drive


FILES = [
    {
        "id": "f-1",
        "name": "Statement of claim.pdf",
        "mimeType": "application/pdf",
        "webViewLink": "https://drive.google.com/file/d/f-1",
    }
]


async def test_link_drive_folder_imports_files_then_lists_them(client: AsyncClient, fake_google):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"])
    drive = _drive_mock(FILES)

    with (
        patch("app.services.google_drive_service.GoogleDriveService", return_value=drive),
        patch("app.api.documents.GoogleDriveService", return_value=drive),
        patch("app.services.billing_service.BillingService.check_feature_access", new=AsyncMock()),
    ):
        linked = await client.post(
            f"/matters/{matter_id}/drive-folder",
            json={"folder_url": "https://drive.google.com/drive/folders/folder-1"},
            headers=firm["headers"],
        )
        listed = await client.get(f"/matters/{matter_id}/drive-files", headers=firm["headers"])

    assert linked.status_code == 200, linked.text
    assert linked.json()["folder_id"] == "folder-1"
    assert linked.json()["imported_count"] == 1
    assert listed.status_code == 200
    assert [f["name"] for f in listed.json()] == ["Statement of claim.pdf"]


async def test_drive_files_empty_when_no_folder_linked(client: AsyncClient, fake_google):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"])
    resp = await client.get(f"/matters/{matter_id}/drive-files", headers=firm["headers"])
    assert resp.status_code == 200
    assert resp.json() == []


async def test_list_firm_templates(client: AsyncClient, fake_google):
    firm = await register_firm(client)
    templates = [{"id": "t-1", "name": "Letter of engagement", "webViewLink": "https://docs.google.com/t-1"}]
    with (
        patch("app.api.documents._get_templates_folder_id", new=AsyncMock(return_value="tpl-folder")),
        patch("app.api.documents.GoogleDocsService") as docs_cls,
    ):
        docs_cls.return_value.list_templates = AsyncMock(return_value=templates)
        resp = await client.get("/documents/templates", headers=firm["headers"])
    assert resp.status_code == 200
    assert resp.json()[0]["name"] == "Letter of engagement"
