"""Shared helpers for API tests: register a firm and get auth headers."""

import uuid

from httpx import AsyncClient

PASSWORD = "TestPass123!"


async def register_firm(client: AsyncClient, label: str | None = None) -> dict:
    """Register a new firm with its own admin. Returns headers, ids and the raw body."""
    label = label or uuid.uuid4().hex[:8]
    resp = await client.post(
        "/auth/register",
        json={
            "org_name": f"Firm {label}",
            "full_name": f"Admin {label}",
            "email": f"admin-{label}@example.ng",
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    token = body["tokens"]["access_token"]
    return {
        "headers": {"Authorization": f"Bearer {token}"},
        "token": token,
        "org_id": body["organisation"]["id"],
        "user_id": body["user"]["id"],
        "email": f"admin-{label}@example.ng",
        "body": body,
    }


async def create_client_and_matter(client: AsyncClient, headers: dict, title: str = "Test Matter") -> tuple[str, str]:
    cl = await client.post("/clients/", json={"name": f"Client for {title}"}, headers=headers)
    assert cl.status_code == 201, cl.text
    m = await client.post(
        "/matters/",
        json={"title": title, "matter_type": "advisory", "client_id": cl.json()["id"]},
        headers=headers,
    )
    assert m.status_code == 201, m.text
    return cl.json()["id"], m.json()["id"]
