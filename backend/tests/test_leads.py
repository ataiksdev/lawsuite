# backend/tests/test_leads.py
"""Leads: create, list and filter, follow-ups, stages, conversion, plan gate, tenancy."""

import uuid
from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token
from app.models.organisation import Organisation
from tests.helpers import register_firm

TODAY = date.today()


async def _set_plan(db_session, org_id: str, plan: str) -> None:
    """Move an org off its free trial and onto `plan`."""
    org = (await db_session.execute(select(Organisation).where(Organisation.id == uuid.UUID(org_id)))).scalar_one()
    org.trial_used = True
    org.plan = plan
    await db_session.commit()


async def _create_lead(client: AsyncClient, headers: dict, **overrides) -> dict:
    payload = {"name": "Chidi Okafor", "source": "whatsapp", **overrides}
    resp = await client.post("/leads/", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_create_lead_with_referral_and_first_follow_up(client: AsyncClient):
    firm = await register_firm(client)
    lead = await _create_lead(
        client,
        firm["headers"],
        name="  Amaka Eze ",
        company="Eze Foods Ltd",
        email="Amaka@EzeFoods.ng",
        source="referral",
        referred_by="Tunde Bakare",
        matter_type="corporate",
        assigned_to=firm["user_id"],
        next_follow_up_on=str(TODAY + timedelta(days=2)),
        follow_up_note="Call about the shareholder agreement",
    )
    assert lead["name"] == "Amaka Eze"
    assert lead["email"] == "amaka@ezefoods.ng"
    assert lead["source"] == "referral"
    assert lead["referred_by"] == "Tunde Bakare"
    assert lead["stage"] == "new"
    assert lead["assignee_name"] == f"Admin {firm['email'].split('-')[1].split('@')[0]}"
    assert lead["next_follow_up_on"] == str(TODAY + timedelta(days=2))
    assert len(lead["follow_ups"]) == 1
    assert lead["follow_ups"][0]["note"] == "Call about the shareholder agreement"


@pytest.mark.asyncio
async def test_lead_cannot_start_as_won(client: AsyncClient):
    firm = await register_firm(client)
    resp = await client.post("/leads/", json={"name": "Won Already", "stage": "won"}, headers=firm["headers"])
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_lead_is_idempotent(client: AsyncClient):
    firm = await register_firm(client)
    first = await _create_lead(client, firm["headers"], idempotency_key="lead-key-1")
    second = await _create_lead(client, firm["headers"], idempotency_key="lead-key-1")
    assert first["id"] == second["id"]
    listed = await client.get("/leads/", headers=firm["headers"])
    assert listed.json()["total"] == 1


@pytest.mark.asyncio
async def test_list_filters_by_source_stage_search_and_due(client: AsyncClient):
    firm = await register_firm(client)
    h = firm["headers"]
    await _create_lead(
        client, h, name="Overdue Olu", source="linkedin", next_follow_up_on=str(TODAY - timedelta(days=1))
    )
    await _create_lead(client, h, name="Today Tola", source="website", next_follow_up_on=str(TODAY))
    later = await _create_lead(client, h, name="Later Lami", source="whatsapp", stage="contacted")
    lost = await _create_lead(client, h, name="Lost Laolu", source="referral")
    resp = await client.patch(
        f"/leads/{lost['id']}", json={"stage": "lost", "lost_reason": "Went elsewhere"}, headers=h
    )
    assert resp.status_code == 200
    assert resp.json()["lost_reason"] == "Went elsewhere"

    # Open leads only by default, soonest follow-up first, none-dated last.
    body = (await client.get("/leads/", headers=h)).json()
    assert [i["name"] for i in body["items"]] == ["Overdue Olu", "Today Tola", "Later Lami"]

    assert (await client.get("/leads/?include_closed=true", headers=h)).json()["total"] == 4
    assert (await client.get("/leads/?source=website", headers=h)).json()["items"][0]["name"] == "Today Tola"
    assert (await client.get("/leads/?stage=lost", headers=h)).json()["items"][0]["name"] == "Lost Laolu"
    assert (await client.get("/leads/?stage=contacted", headers=h)).json()["items"][0]["id"] == later["id"]
    assert (await client.get("/leads/?search=tola", headers=h)).json()["total"] == 1
    assert [i["name"] for i in (await client.get("/leads/?due=overdue", headers=h)).json()["items"]] == ["Overdue Olu"]
    assert [i["name"] for i in (await client.get("/leads/?due=today", headers=h)).json()["items"]] == ["Today Tola"]

    summary = (await client.get("/leads/summary", headers=h)).json()
    assert summary["by_stage"]["new"] == 2
    assert summary["by_stage"]["contacted"] == 1
    assert summary["by_stage"]["lost"] == 1
    assert summary["by_source"]["referral"] == 0  # lost leads aren't counted as open
    assert summary["by_source"]["linkedin"] == 1
    assert summary["overdue_follow_ups"] == 1
    assert summary["due_today_follow_ups"] == 1

    due = (await client.get("/leads/follow-ups/due", headers=h)).json()
    assert [d["lead_name"] for d in due] == ["Overdue Olu", "Today Tola"]


@pytest.mark.asyncio
async def test_follow_ups_keep_next_follow_up_date_in_step(client: AsyncClient):
    firm = await register_firm(client)
    h = firm["headers"]
    lead = await _create_lead(client, h, next_follow_up_on=str(TODAY + timedelta(days=5)))

    resp = await client.post(
        f"/leads/{lead['id']}/follow-ups",
        json={"due_on": str(TODAY + timedelta(days=1)), "note": "Send fee proposal"},
        headers=h,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["next_follow_up_on"] == str(TODAY + timedelta(days=1))
    sooner = next(f for f in body["follow_ups"] if f["note"] == "Send fee proposal")

    # Ticking the sooner one done moves the date to the later one.
    resp = await client.patch(f"/leads/{lead['id']}/follow-ups/{sooner['id']}", json={"completed": True}, headers=h)
    assert resp.status_code == 200
    assert resp.json()["next_follow_up_on"] == str(TODAY + timedelta(days=5))
    done = next(f for f in resp.json()["follow_ups"] if f["id"] == sooner["id"])
    assert done["completed_at"] is not None

    # Undoing it brings it back.
    resp = await client.patch(f"/leads/{lead['id']}/follow-ups/{sooner['id']}", json={"completed": False}, headers=h)
    assert resp.json()["next_follow_up_on"] == str(TODAY + timedelta(days=1))

    # Deleting every follow-up clears the date.
    for fu in resp.json()["follow_ups"]:
        resp = await client.delete(f"/leads/{lead['id']}/follow-ups/{fu['id']}", headers=h)
        assert resp.status_code == 200
    assert resp.json()["next_follow_up_on"] is None
    assert resp.json()["follow_ups"] == []


@pytest.mark.asyncio
async def test_stage_cannot_be_set_to_won_without_converting(client: AsyncClient):
    firm = await register_firm(client)
    lead = await _create_lead(client, firm["headers"])
    resp = await client.patch(f"/leads/{lead['id']}", json={"stage": "won"}, headers=firm["headers"])
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_update_ignores_null_on_required_fields_and_clears_optional_ones(client: AsyncClient):
    firm = await register_firm(client)
    lead = await _create_lead(client, firm["headers"], company="Okafor Ltd", stage="contacted")
    resp = await client.patch(
        f"/leads/{lead['id']}",
        json={"name": None, "source": None, "stage": None, "company": None},
        headers=firm["headers"],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Chidi Okafor"
    assert body["source"] == "whatsapp"
    assert body["stage"] == "contacted"
    assert body["company"] is None


@pytest.mark.asyncio
async def test_convert_creates_client_and_intake_matter(client: AsyncClient):
    firm = await register_firm(client)
    h = firm["headers"]
    lead = await _create_lead(
        client,
        h,
        name="Bisi Adewale",
        company="Adewale Logistics",
        email="bisi@adewale.ng",
        phone="+234 803 000 0000",
        source="referral",
        referred_by="Kemi Ojo",
        matter_type="labour",
        stage="consultation_booked",
    )

    resp = await client.post(f"/leads/{lead['id']}/convert", json={}, headers=h)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["client_created"] is True
    assert body["lead"]["stage"] == "won"
    assert body["lead"]["client_id"] == body["client_id"]
    assert body["lead"]["matter_id"] == body["matter_id"]
    assert body["lead"]["converted_at"] is not None

    new_client = (await client.get(f"/clients/{body['client_id']}", headers=h)).json()
    assert new_client["name"] == "Adewale Logistics"
    assert new_client["client_type"] == "corporate"
    assert new_client["email"] == "bisi@adewale.ng"
    assert "referred by Kemi Ojo" in new_client["notes"]
    assert "Contact person: Bisi Adewale." in new_client["notes"]

    matter = (await client.get(f"/matters/{body['matter_id']}", headers=h)).json()
    assert matter["status"] == "intake"
    assert matter["matter_type"] == "labour"
    assert matter["title"] == "Intake: Adewale Logistics"
    assert matter["client_id"] == body["client_id"]
    assert matter["reference_no"] == body["matter_reference_no"]

    # A second conversion is refused, and its stage is now fixed.
    again = await client.post(f"/leads/{lead['id']}/convert", json={}, headers=h)
    assert again.status_code == 409
    resp = await client.patch(f"/leads/{lead['id']}", json={"stage": "contacted"}, headers=h)
    assert resp.status_code == 409

    # Won leads drop off the open list.
    assert (await client.get("/leads/", headers=h)).json()["total"] == 0


@pytest.mark.asyncio
async def test_convert_with_overrides_and_existing_client(client: AsyncClient):
    firm = await register_firm(client)
    h = firm["headers"]
    existing = await client.post("/clients/", json={"name": "Okon Holdings"}, headers=h)
    lead = await _create_lead(client, h, name="Okon Etim")

    resp = await client.post(
        f"/leads/{lead['id']}/convert",
        json={
            "existing_client_id": existing.json()["id"],
            "matter": {"title": "Share sale advice", "matter_type": "transactional"},
        },
        headers=h,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["client_created"] is False
    assert body["client_id"] == existing.json()["id"]
    matter = (await client.get(f"/matters/{body['matter_id']}", headers=h)).json()
    assert matter["title"] == "Share sale advice"
    assert matter["matter_type"] == "transactional"
    assert (await client.get("/clients/", headers=h)).json()["total"] == 1


@pytest.mark.asyncio
async def test_convert_refuses_lost_lead(client: AsyncClient):
    firm = await register_firm(client)
    lead = await _create_lead(client, firm["headers"])
    await client.patch(f"/leads/{lead['id']}", json={"stage": "lost"}, headers=firm["headers"])
    resp = await client.post(f"/leads/{lead['id']}/convert", json={}, headers=firm["headers"])
    assert resp.status_code == 409
    assert (await client.get("/clients/", headers=firm["headers"])).json()["total"] == 0


@pytest.mark.asyncio
async def test_failed_conversion_leaves_no_client_behind(client: AsyncClient):
    """If the matter can't be created, the client made for it is removed again."""
    firm = await register_firm(client)
    h = firm["headers"]
    lead = await _create_lead(client, h)

    from unittest.mock import patch

    from fastapi import HTTPException

    async def _boom(*args, **kwargs):
        raise HTTPException(status_code=500, detail="matter create failed")

    with patch("app.services.matter_service.MatterService.create_matter", _boom):
        resp = await client.post(f"/leads/{lead['id']}/convert", json={}, headers=h)
    assert resp.status_code == 500
    assert (await client.get("/clients/?include_inactive=true", headers=h)).json()["total"] == 0
    after = (await client.get(f"/leads/{lead['id']}", headers=h)).json()
    assert after["stage"] == "new"
    assert after["client_id"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("plan", ["free", "solo"])
async def test_leads_need_professional_or_higher(client: AsyncClient, db_session, plan):
    firm = await register_firm(client)
    await _set_plan(db_session, firm["org_id"], plan)
    for method, url in [("get", "/leads/"), ("get", "/leads/summary"), ("post", "/leads/")]:
        kwargs = {"json": {"name": "Blocked Lead"}} if method == "post" else {}
        resp = await getattr(client, method)(url, headers=firm["headers"], **kwargs)
        assert resp.status_code == 402, (plan, url, resp.text)
        assert "Professional or higher" in resp.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize("plan", ["pro", "firm", "agency"])
async def test_leads_open_on_professional_and_up(client: AsyncClient, db_session, plan):
    firm = await register_firm(client)
    await _set_plan(db_session, firm["org_id"], plan)
    await _create_lead(client, firm["headers"])
    assert (await client.get("/leads/", headers=firm["headers"])).status_code == 200


@pytest.mark.asyncio
async def test_leads_are_isolated_between_firms(client: AsyncClient):
    firm_a = await register_firm(client)
    firm_b = await register_firm(client)
    lead = await _create_lead(client, firm_a["headers"])

    assert (await client.get(f"/leads/{lead['id']}", headers=firm_b["headers"])).status_code == 404
    assert (
        await client.patch(f"/leads/{lead['id']}", json={"name": "Hijacked"}, headers=firm_b["headers"])
    ).status_code == 404
    assert (await client.post(f"/leads/{lead['id']}/convert", json={}, headers=firm_b["headers"])).status_code == 404
    assert (await client.get("/leads/", headers=firm_b["headers"])).json()["total"] == 0

    # A user from another firm can't be made the lead's owner.
    resp = await client.patch(
        f"/leads/{lead['id']}", json={"assigned_to": firm_b["user_id"]}, headers=firm_a["headers"]
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_viewer_can_read_but_not_write_leads(client: AsyncClient):
    firm = await register_firm(client)
    lead = await _create_lead(client, firm["headers"])
    viewer = {
        "Authorization": "Bearer " + create_access_token(subject=firm["user_id"], org_id=firm["org_id"], role="viewer")
    }
    assert (await client.get(f"/leads/{lead['id']}", headers=viewer)).status_code == 200
    assert (await client.post("/leads/", json={"name": "Nope Lead"}, headers=viewer)).status_code == 403
    assert (await client.post(f"/leads/{lead['id']}/convert", json={}, headers=viewer)).status_code == 403


@pytest.mark.asyncio
async def test_delete_lead_keeps_converted_client(client: AsyncClient):
    firm = await register_firm(client)
    h = firm["headers"]
    lead = await _create_lead(client, h)
    converted = (await client.post(f"/leads/{lead['id']}/convert", json={}, headers=h)).json()
    assert (await client.delete(f"/leads/{lead['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/leads/{lead['id']}", headers=h)).status_code == 404
    assert (await client.get(f"/clients/{converted['client_id']}", headers=h)).status_code == 200
