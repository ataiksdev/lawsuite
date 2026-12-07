# backend/tests/test_sync.py
import uuid

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token

REGISTER = {
    "org_name": "Sync Test Firm",
    "full_name": "Chidinma Eze",
    "email": "chidinma@synctest.ng",
    "password": "TestPass123!",
}


async def _register(client: AsyncClient) -> tuple[str, str, str]:
    """Returns (admin_token, user_id, org_id)."""
    reg = await client.post("/auth/register", json=REGISTER)
    body = reg.json()
    return body["tokens"]["access_token"], body["user"]["id"], body["organisation"]["id"]


def _headers_as(user_id: str, org_id: str, role: str) -> dict:
    token = create_access_token(subject=user_id, org_id=org_id, role=role)
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_get_changes_returns_org_data(client: AsyncClient):
    token, _, _ = await _register(client)
    headers = {"Authorization": f"Bearer {token}"}
    await client.post("/clients/", json={"name": "Synced Client"}, headers=headers)

    resp = await client.get("/sync/changes", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert "server_time" in body
    names = [c["name"] for c in body["tables"]["clients"]]
    assert "Synced Client" in names


@pytest.mark.asyncio
async def test_get_changes_since_filters_out_earlier_rows(client: AsyncClient):
    token, _, _ = await _register(client)
    headers = {"Authorization": f"Bearer {token}"}
    await client.post("/clients/", json={"name": "Before Cursor"}, headers=headers)

    cursor = (await client.get("/sync/changes", headers=headers)).json()["server_time"]

    await client.post("/clients/", json={"name": "After Cursor"}, headers=headers)

    resp = await client.get("/sync/changes", params={"since": cursor}, headers=headers)
    names = [c["name"] for c in resp.json()["tables"]["clients"]]
    assert "After Cursor" in names
    assert "Before Cursor" not in names


@pytest.mark.asyncio
async def test_sensitive_fields_never_returned(client: AsyncClient):
    token, _, _ = await _register(client)
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.get("/sync/changes", headers=headers)
    tables = resp.json()["tables"]

    # Regression guard: users is scoped via a join through
    # organisation_members, and a wrong join condition previously made
    # this silently return zero rows -- which made every assertion below
    # vacuously true without actually checking anything. Assert something
    # is here first, or the checks below prove nothing.
    assert len(tables["users"]) >= 1

    for org in tables["organisations"]:
        assert "google_access_token" not in org
        assert "google_refresh_token" not in org
    for user in tables["users"]:
        assert "hashed_password" not in user
        assert "mfa_secret" not in user
        assert "password_reset_token" not in user
        assert "invite_token" not in user


@pytest.mark.asyncio
async def test_apply_inserts_then_updates_same_row(client: AsyncClient):
    token, user_id, org_id = await _register(client)
    headers = {"Authorization": f"Bearer {token}"}

    new_id = str(uuid.uuid4())
    row = {
        "id": new_id,
        "organisation_id": org_id,
        "name": "Pushed Client",
        "email": None,
        "phone": None,
        "billing_address": None,
        "tin": None,
        "notes": None,
        "is_active": True,
        "idempotency_key": None,
    }
    resp = await client.post("/sync/apply", json={"tables": {"clients": [row]}}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["written"]["clients"] == 1

    get_resp = await client.get(f"/clients/{new_id}", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["name"] == "Pushed Client"

    # Re-apply with a changed name -- should update, not duplicate
    row["name"] = "Pushed Client Renamed"
    resp2 = await client.post("/sync/apply", json={"tables": {"clients": [row]}}, headers=headers)
    assert resp2.json()["written"]["clients"] == 1

    get_resp2 = await client.get(f"/clients/{new_id}", headers=headers)
    assert get_resp2.json()["name"] == "Pushed Client Renamed"

    list_resp = await client.get("/clients/", headers=headers)
    matching = [c for c in list_resp.json()["items"] if c["id"] == new_id]
    assert len(matching) == 1


@pytest.mark.asyncio
async def test_apply_accepts_timestamps_as_fetched_from_changes(client: AsyncClient):
    """
    Regression test: a row round-tripped through GET /sync/changes (which
    always includes created_at/updated_at as ISO strings, e.g.
    "2026-08-06T20:36:38.234395Z") must be acceptable as-is to POST
    /sync/apply on the other side -- that's the actual shape every real
    sync exchanges. A hand-built payload that omits the timestamp fields
    (as the insert/update test above does) never exercises this and
    previously hid a bug where asyncpg rejected the ISO string outright.
    """
    source_token, _, source_org_id = await _register(client)
    source_headers = {"Authorization": f"Bearer {source_token}"}
    await client.post("/clients/", json={"name": "Timestamped Client"}, headers=source_headers)

    changes = (await client.get("/sync/changes", headers=source_headers)).json()
    fetched_row = next(c for c in changes["tables"]["clients"] if c["name"] == "Timestamped Client")
    assert fetched_row["created_at"].endswith("Z")
    assert fetched_row["updated_at"].endswith("Z")

    dest_reg = await client.post(
        "/auth/register",
        json={
            "org_name": "Sync Test Firm 2",
            "full_name": "Amara Obi",
            "email": "amara@synctest.ng",
            "password": "TestPass123!",
        },
    )
    dest_body = dest_reg.json()
    dest_headers = {"Authorization": f"Bearer {dest_body['tokens']['access_token']}"}
    dest_org_id = dest_body["organisation"]["id"]
    fetched_row["organisation_id"] = dest_org_id

    resp = await client.post("/sync/apply", json={"tables": {"clients": [fetched_row]}}, headers=dest_headers)
    assert resp.status_code == 200
    assert resp.json()["written"]["clients"] == 1

    get_resp = await client.get(f"/clients/{fetched_row['id']}", headers=dest_headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["name"] == "Timestamped Client"


@pytest.mark.asyncio
async def test_apply_accepts_date_only_fields_as_fetched_from_changes(client: AsyncClient):
    """
    Regression test: plain Date columns (invoices.issue_date/due_date,
    reports.date_from/date_to, disbursements.incurred_at, tasks.due_date)
    are a different SQLAlchemy type from DateTime -- the DateTime coercion
    fix above didn't cover them, and asyncpg rejected a bare "2026-03-01"
    string the same way it rejected un-coerced timestamps.
    """
    source_token, _, source_org_id = await _register(client)
    source_headers = {"Authorization": f"Bearer {source_token}"}

    cl = await client.post("/clients/", json={"name": "Date Field Client"}, headers=source_headers)
    client_id = cl.json()["id"]
    inv = await client.post(
        "/invoices",
        json={
            "client_id": client_id,
            "vat_enabled": False,
            "wht_enabled": False,
            "due_date": "2026-04-14",
            "line_items": [
                {"kind": "professional_fee", "description": "Work", "unit_amount_kobo": 100_00, "quantity": 1}
            ],
        },
        headers=source_headers,
    )
    assert inv.status_code == 201

    changes = (await client.get("/sync/changes", headers=source_headers)).json()
    fetched_row = changes["tables"]["invoices"][0]
    assert fetched_row["due_date"] == "2026-04-14"

    dest_reg = await client.post(
        "/auth/register",
        json={
            "org_name": "Sync Test Firm 3",
            "full_name": "Chike Nwosu",
            "email": "chike@synctest.ng",
            "password": "TestPass123!",
        },
    )
    dest_body = dest_reg.json()
    dest_headers = {"Authorization": f"Bearer {dest_body['tokens']['access_token']}"}
    fetched_row["organisation_id"] = dest_body["organisation"]["id"]
    # client_id is NOT NULL -- a real sync would also carry the client row
    # over, but that's covered by the earlier client-sync test; here we
    # only need some valid client on the destination org to satisfy the FK.
    dest_client = await client.post("/clients/", json={"name": "Dest Client"}, headers=dest_headers)
    fetched_row["client_id"] = dest_client.json()["id"]

    resp = await client.post("/sync/apply", json={"tables": {"invoices": [fetched_row]}}, headers=dest_headers)
    assert resp.status_code == 200
    assert resp.json()["written"]["invoices"] == 1


@pytest.mark.asyncio
async def test_apply_writes_dependent_tables_regardless_of_payload_order(client: AsyncClient):
    """
    Regression test: apply_changes must write tables in FK-dependency
    order (users before matters, etc.) rather than trusting whatever
    order the client's JSON body happened to list them in -- a real sync
    pulling a never-before-seen user together with a matter assigned to
    them previously 500'd with a ForeignKeyViolationError when matters
    landed first. Deliberately puts "matters" before "users" and "clients"
    in the dict below to prove the server reorders, not the test.
    """
    token, _, org_id = await _register(client)
    headers = {"Authorization": f"Bearer {token}"}

    new_user_id = str(uuid.uuid4())
    new_client_id = str(uuid.uuid4())
    new_matter_id = str(uuid.uuid4())

    payload = {
        "tables": {
            "matters": [
                {
                    "id": new_matter_id,
                    "organisation_id": org_id,
                    "client_id": new_client_id,
                    "assigned_to": new_user_id,
                    "idempotency_key": None,
                    "title": "Out-of-order Matter",
                    "reference_no": "OOO-001",
                    "matter_type": "advisory",
                    "status": "intake",
                    "description": None,
                }
            ],
            "clients": [
                {
                    "id": new_client_id,
                    "organisation_id": org_id,
                    "name": "Out-of-order Client",
                    "email": None,
                    "phone": None,
                    "billing_address": None,
                    "tin": None,
                    "notes": None,
                    "is_active": True,
                    "idempotency_key": None,
                }
            ],
            "users": [
                {
                    "id": new_user_id,
                    "email": "oo-user@synctest.ng",
                    "full_name": "Out Of Order",
                    "is_active": True,
                    "is_verified": False,
                }
            ],
        }
    }

    resp = await client.post("/sync/apply", json=payload, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["written"]["users"] == 1
    assert body["written"]["clients"] == 1
    assert body["written"]["matters"] == 1


@pytest.mark.asyncio
async def test_apply_reassigns_matter_from_removed_user_and_audit_logs_it(client: AsyncClient):
    """
    Regression test for the real-world case that motivated this: a matter
    synced in from the other side is assigned to a user who was removed
    from the org there (their user row still exists, just isn't an org
    member any more, so /sync/changes never hands them over) -- their old
    assignment shouldn't kill the whole sync. It should land on the admin
    who ran the sync, and be visible in the audit log rather than silently
    rewritten.
    """
    token, admin_user_id, org_id = await _register(client)
    headers = {"Authorization": f"Bearer {token}"}

    cl = await client.post("/clients/", json={"name": "Orphaned Assignment Client"}, headers=headers)
    client_id = cl.json()["id"]

    removed_user_id = str(uuid.uuid4())  # never sent in this payload -- stands in for a removed teammate
    matter_id = str(uuid.uuid4())
    payload = {
        "tables": {
            "matters": [
                {
                    "id": matter_id,
                    "organisation_id": org_id,
                    "client_id": client_id,
                    "assigned_to": removed_user_id,
                    "idempotency_key": None,
                    "title": "Matter From Removed Assignee",
                    "reference_no": "RA-001",
                    "matter_type": "advisory",
                    "status": "intake",
                    "description": None,
                }
            ]
        }
    }

    resp = await client.post("/sync/apply", json=payload, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["written"]["matters"] == 1

    matter = await client.get(f"/matters/{matter_id}", headers=headers)
    assert matter.json()["assigned_to"] == admin_user_id

    audit = await client.get("/audit-logs", headers=headers)
    entries = audit.json()["items"]
    reassignment = next(e for e in entries if e["action"] == "sync.reassigned_missing_user")
    assert reassignment["entity_id"] == matter_id
    assert reassignment["actor_id"] == admin_user_id
    assert reassignment["entry_metadata"]["previous_user_id"] == removed_user_id


@pytest.mark.asyncio
async def test_apply_never_touches_billing_fields_on_organisations(client: AsyncClient, db_session):
    """
    Regression test: paystack_customer_code (and the rest of an org's
    billing/integration state) is owned by whichever environment set it
    up, not portable sync data. Real-world failure this reproduces: a
    desktop install's local org still carried its real
    paystack_customer_code, and pushing it collided with an unrelated
    org's pre-existing value in production on that UNIQUE column,
    500ing the whole apply with a UniqueViolationError. Seeds that exact
    collision directly against the DB (no API surface sets
    paystack_customer_code) and confirms sync/apply no longer even
    attempts to write it.
    """
    from sqlalchemy import select

    from app.models.organisation import Organisation

    token, _, org_id = await _register(client)
    headers = {"Authorization": f"Bearer {token}"}

    other_org_id = str(uuid.uuid4())
    db_session.add(
        Organisation(
            id=other_org_id,
            name="Unrelated Org",
            slug=f"unrelated-{other_org_id[:8]}",
            paystack_customer_code="CUS_collision123",
        )
    )
    await db_session.commit()

    row = {
        "id": org_id,
        "name": "Sync Test Firm",
        "slug": "sync-test-firm",
        "is_active": True,
        "paystack_customer_code": "CUS_collision123",  # would violate the UNIQUE constraint if actually written
        "plan": "pro",  # would silently change the org's billing tier if actually written
        "tin": "TIN-12345",
    }
    resp = await client.post("/sync/apply", json={"tables": {"organisations": [row]}}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["written"]["organisations"] == 1

    org = (await db_session.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one()
    assert org.paystack_customer_code is None  # untouched -- never even attempted
    assert org.plan == "free"  # untouched, not silently changed to "pro"
    assert org.tin == "TIN-12345"  # ordinary profile field still applies normally


@pytest.mark.asyncio
async def test_apply_ignores_row_claiming_another_org(client: AsyncClient):
    token_a, _, org_a = await _register(client)
    headers_a = {"Authorization": f"Bearer {token_a}"}

    other_org_id = str(uuid.uuid4())
    row = {
        "id": str(uuid.uuid4()),
        "organisation_id": other_org_id,  # doesn't match the caller's own org
        "name": "Should Not Land Anywhere",
        "email": None,
        "phone": None,
        "billing_address": None,
        "tin": None,
        "notes": None,
        "is_active": True,
        "idempotency_key": None,
    }
    resp = await client.post("/sync/apply", json={"tables": {"clients": [row]}}, headers=headers_a)
    assert resp.status_code == 200
    assert resp.json()["written"]["clients"] == 0

    list_resp = await client.get("/clients/", headers=headers_a)
    assert all(c["name"] != "Should Not Land Anywhere" for c in list_resp.json()["items"])


@pytest.mark.asyncio
async def test_viewer_forbidden_from_sync_endpoints(client: AsyncClient):
    _, user_id, org_id = await _register(client)
    viewer_headers = _headers_as(user_id, org_id, "viewer")

    assert (await client.get("/sync/changes", headers=viewer_headers)).status_code == 403
    assert (await client.post("/sync/apply", json={"tables": {}}, headers=viewer_headers)).status_code == 403


@pytest.mark.asyncio
async def test_member_forbidden_from_sync_endpoints(client: AsyncClient):
    _, user_id, org_id = await _register(client)
    member_headers = _headers_as(user_id, org_id, "member")

    assert (await client.get("/sync/changes", headers=member_headers)).status_code == 403
    assert (await client.post("/sync/apply", json={"tables": {}}, headers=member_headers)).status_code == 403


@pytest.mark.asyncio
async def test_invoice_line_item_apply_recomputes_totals(client: AsyncClient):
    token, _, org_id = await _register(client)
    headers = {"Authorization": f"Bearer {token}"}

    cl = await client.post("/clients/", json={"name": "Invoice Client"}, headers=headers)
    client_id = cl.json()["id"]

    inv = await client.post(
        "/invoices",
        json={
            "client_id": client_id,
            "vat_enabled": False,
            "wht_enabled": False,
            "line_items": [
                {"kind": "professional_fee", "description": "Initial", "unit_amount_kobo": 100_00, "quantity": 1}
            ],
        },
        headers=headers,
    )
    assert inv.status_code == 201
    invoice_id = inv.json()["id"]
    original_total = inv.json()["total_kobo"]
    line_item_id = inv.json()["line_items"][0]["id"]

    # Push an updated amount for the existing line item via sync, bypassing
    # the normal PATCH endpoint (which would recompute on its own) --
    # this is exactly the path that needs the sync-side recompute hook.
    row = {
        "id": line_item_id,
        "organisation_id": org_id,
        "invoice_id": invoice_id,
        "kind": "professional_fee",
        "description": "Initial",
        "quantity": "1",
        "unit_amount_kobo": 500_00,
        "amount_kobo": 500_00,
        "matter_id": None,
        "fee_arrangement_id": None,
        "is_vatable": True,
        "is_wht_applicable": True,
    }
    apply_resp = await client.post("/sync/apply", json={"tables": {"invoice_line_items": [row]}}, headers=headers)
    assert apply_resp.status_code == 200

    get_resp = await client.get(f"/invoices/{invoice_id}", headers=headers)
    new_total = get_resp.json()["total_kobo"]
    assert new_total != original_total
    assert new_total == 500_00
