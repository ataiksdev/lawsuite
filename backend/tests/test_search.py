"""Global search: finds matters, clients, notes and tasks, only within the firm."""

from httpx import AsyncClient

from tests.helpers import create_client_and_matter, register_firm


async def test_search_finds_matters_clients_notes_and_tasks(client: AsyncClient):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"], title="Okonkwo Land Dispute")
    await client.post("/notes", json={"title": "Okonkwo meeting", "body": "x"}, headers=firm["headers"])
    await client.post(f"/matters/{matter_id}/tasks", json={"title": "File Okonkwo brief"}, headers=firm["headers"])

    resp = await client.get("/search", params={"q": "okonkwo"}, headers=firm["headers"])
    assert resp.status_code == 200
    kinds = {hit["kind"] for hit in resp.json()["results"]}
    assert {"matter", "client", "note", "task"} <= kinds


async def test_search_never_returns_another_firms_records(client: AsyncClient):
    owner = await register_firm(client, "owner")
    other = await register_firm(client, "other")
    await create_client_and_matter(client, owner["headers"], title="Confidential Adeyemi Merger")

    resp = await client.get("/search", params={"q": "Adeyemi"}, headers=other["headers"])
    assert resp.status_code == 200
    assert resp.json()["results"] == []


async def test_search_validates_query(client: AsyncClient):
    firm = await register_firm(client)
    assert (await client.get("/search", params={"q": "a"}, headers=firm["headers"])).status_code == 422
    assert (await client.get("/search", params={"q": "abc"})).status_code == 401
