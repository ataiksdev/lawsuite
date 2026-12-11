# backend/tests/api/test_clients.py
import pytest
from httpx import AsyncClient

REGISTER = {
    "org_name": "Client Test Firm",
    "full_name": "Ngozi Adeyemi",
    "email": "ngozi@clienttest.ng",
    "password": "TestPass123!",
}

CLIENT_PAYLOAD = {
    "name": "Acme Industries",
    "email": "legal@acme.ng",
    "phone": "+234 801 000 0001",
}


async def get_token(client: AsyncClient) -> str:
    reg = await client.post("/auth/register", json=REGISTER)
    return reg.json()["tokens"]["access_token"]


@pytest.mark.asyncio
async def test_create_client(client: AsyncClient):
    token = await get_token(client)
    resp = await client.post("/clients/", json=CLIENT_PAYLOAD, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Acme Industries"
    assert body["email"] == "legal@acme.ng"
    assert body["is_active"] is True


@pytest.mark.asyncio
async def test_list_clients(client: AsyncClient):
    token = await get_token(client)
    headers = {"Authorization": f"Bearer {token}"}
    await client.post("/clients/", json=CLIENT_PAYLOAD, headers=headers)
    await client.post("/clients/", json={**CLIENT_PAYLOAD, "name": "Beta Corp"}, headers=headers)

    resp = await client.get("/clients/", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert len(body["items"]) == 2


@pytest.mark.asyncio
async def test_list_clients_search(client: AsyncClient):
    token = await get_token(client)
    headers = {"Authorization": f"Bearer {token}"}
    await client.post("/clients/", json=CLIENT_PAYLOAD, headers=headers)
    await client.post("/clients/", json={**CLIENT_PAYLOAD, "name": "Beta Corp"}, headers=headers)

    resp = await client.get("/clients/?search=beta", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    assert resp.json()["items"][0]["name"] == "Beta Corp"


@pytest.mark.asyncio
async def test_get_client(client: AsyncClient):
    token = await get_token(client)
    headers = {"Authorization": f"Bearer {token}"}
    created = await client.post("/clients/", json=CLIENT_PAYLOAD, headers=headers)
    client_id = created.json()["id"]

    resp = await client.get(f"/clients/{client_id}", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["id"] == client_id


@pytest.mark.asyncio
async def test_update_client(client: AsyncClient):
    token = await get_token(client)
    headers = {"Authorization": f"Bearer {token}"}
    created = await client.post("/clients/", json=CLIENT_PAYLOAD, headers=headers)
    client_id = created.json()["id"]

    resp = await client.patch(
        f"/clients/{client_id}",
        json={"phone": "+234 802 999 8888"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["phone"] == "+234 802 999 8888"
    assert resp.json()["name"] == "Acme Industries"


@pytest.mark.asyncio
async def test_delete_empty_client_is_hard_deleted(client: AsyncClient):
    """A client with no matters or invoices has no history worth archiving —
    it's permanently deleted rather than soft-deleted. See
    test_idempotency_and_deletes.py for the archive-when-non-empty case and
    the audit log assertion."""
    token = await get_token(client)
    headers = {"Authorization": f"Bearer {token}"}
    created = await client.post("/clients/", json=CLIENT_PAYLOAD, headers=headers)
    client_id = created.json()["id"]

    resp = await client.delete(f"/clients/{client_id}", headers=headers)
    assert resp.status_code == 200

    # Gone entirely — not just soft-deleted.
    list_resp = await client.get("/clients/", headers=headers)
    assert list_resp.json()["total"] == 0
    list_resp = await client.get("/clients/?include_inactive=true", headers=headers)
    assert list_resp.json()["total"] == 0
    get_resp = await client.get(f"/clients/{client_id}", headers=headers)
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_client_not_found(client: AsyncClient):
    token = await get_token(client)
    headers = {"Authorization": f"Bearer {token}"}
    import uuid

    resp = await client.get(f"/clients/{uuid.uuid4()}", headers=headers)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_client_isolation(client: AsyncClient):
    """Client from org A must not be visible to org B."""
    token_a = await get_token(client)
    created = await client.post("/clients/", json=CLIENT_PAYLOAD, headers={"Authorization": f"Bearer {token_a}"})
    client_id = created.json()["id"]

    reg_b = await client.post("/auth/register", json={**REGISTER, "email": "orgb@test.ng", "org_name": "Org B"})
    token_b = reg_b.json()["tokens"]["access_token"]

    resp = await client.get(f"/clients/{client_id}", headers={"Authorization": f"Bearer {token_b}"})
    assert resp.status_code == 404


async def _client_with_matter_and_task(client: AsyncClient, headers: dict) -> tuple[str, str, str]:
    cl = await client.post("/clients/", json=CLIENT_PAYLOAD, headers=headers)
    client_id = cl.json()["id"]
    m = await client.post(
        "/matters/",
        json={"title": "Supply dispute", "matter_type": "litigation", "client_id": client_id},
        headers=headers,
    )
    matter_id = m.json()["id"]
    t = await client.post(f"/matters/{matter_id}/tasks", json={"title": "File claim"}, headers=headers)
    assert t.status_code == 201, t.text
    return client_id, matter_id, t.json()["id"]


async def _assert_work_archived(client: AsyncClient, headers: dict, matter_id: str) -> None:
    matter = await client.get(f"/matters/{matter_id}", headers=headers)
    assert matter.json()["status"] == "archived"
    tasks = await client.get(f"/matters/{matter_id}/tasks", params={"status": "archived"}, headers=headers)
    assert tasks.json()["total"] == 1


@pytest.mark.asyncio
async def test_archiving_client_archives_its_matters_and_tasks(client: AsyncClient):
    headers = {"Authorization": f"Bearer {await get_token(client)}"}
    client_id, matter_id, _ = await _client_with_matter_and_task(client, headers)

    resp = await client.delete(f"/clients/{client_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    await _assert_work_archived(client, headers, matter_id)
