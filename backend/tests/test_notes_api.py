"""Notes API: list, get, update, delete, and isolation between firms."""

from httpx import AsyncClient

from tests.helpers import create_client_and_matter, register_firm


async def _note(client: AsyncClient, headers: dict, **extra) -> dict:
    resp = await client.post(
        "/notes", json={"title": "Call notes", "body": "Spoke with client", **extra}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_list_notes_filters_by_matter(client: AsyncClient):
    firm = await register_firm(client)
    _, matter_id = await create_client_and_matter(client, firm["headers"])
    linked = await _note(client, firm["headers"], matter_id=matter_id)
    await _note(client, firm["headers"], title="Standalone")

    all_notes = await client.get("/notes", headers=firm["headers"])
    assert all_notes.status_code == 200
    assert len(all_notes.json()) == 2

    filtered = await client.get("/notes", params={"matter_id": matter_id}, headers=firm["headers"])
    assert [n["id"] for n in filtered.json()] == [linked["id"]]


async def test_get_update_and_delete_note(client: AsyncClient):
    firm = await register_firm(client)
    note = await _note(client, firm["headers"])

    got = await client.get(f"/notes/{note['id']}", headers=firm["headers"])
    assert got.status_code == 200
    assert got.json()["title"] == "Call notes"

    updated = await client.patch(
        f"/notes/{note['id']}", json={"title": "Updated title", "body": "New body"}, headers=firm["headers"]
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Updated title"
    assert updated.json()["body"] == "New body"

    deleted = await client.delete(f"/notes/{note['id']}", headers=firm["headers"])
    assert deleted.status_code == 204
    assert (await client.get(f"/notes/{note['id']}", headers=firm["headers"])).status_code == 404


async def test_update_note_rejects_empty_content(client: AsyncClient):
    firm = await register_firm(client)
    note = await _note(client, firm["headers"])
    resp = await client.patch(f"/notes/{note['id']}", json={"body": "   "}, headers=firm["headers"])
    assert resp.status_code == 422


async def test_note_from_another_firm_is_invisible(client: AsyncClient):
    owner = await register_firm(client, "owner")
    other = await register_firm(client, "other")
    note = await _note(client, owner["headers"])

    assert (await client.get(f"/notes/{note['id']}", headers=other["headers"])).status_code == 404
    assert (await client.get("/notes", headers=other["headers"])).json() == []
    patch = await client.patch(f"/notes/{note['id']}", json={"title": "Hijacked"}, headers=other["headers"])
    assert patch.status_code == 404
    await client.delete(f"/notes/{note['id']}", headers=other["headers"])
    still_there = await client.get(f"/notes/{note['id']}", headers=owner["headers"])
    assert still_there.status_code == 200
    assert still_there.json()["title"] == "Call notes"


async def test_notes_require_auth(client: AsyncClient):
    assert (await client.get("/notes")).status_code == 401
