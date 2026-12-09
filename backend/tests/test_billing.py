# backend/tests/api/test_billing.py
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

REGISTER = {
    "org_name": "Billing Test Firm",
    "full_name": "Emeka Obi",
    "email": "emeka@billingtest.ng",
    "password": "TestPass123!",
}


PLAN_CODES = {
    "paystack_solo_plan_code": "PLN_solo_monthly",
    "paystack_solo_annual_plan_code": "PLN_solo_annual",
    "paystack_pro_plan_code": "PLN_pro_monthly",
    "paystack_pro_annual_plan_code": "PLN_pro_annual",
    "paystack_firm_plan_code": "PLN_firm_monthly",
    "paystack_firm_annual_plan_code": "PLN_firm_annual",
    "paystack_agency_plan_code": "PLN_agency_monthly",
    "paystack_agency_annual_plan_code": "PLN_agency_annual",
}


@pytest.fixture(autouse=True)
def configured_plan_codes(monkeypatch):
    """Every paid plan and interval has a Paystack plan code, as in production."""
    from app.core.config import settings

    for key, value in PLAN_CODES.items():
        monkeypatch.setattr(settings, key, value)


async def get_admin_token(client: AsyncClient) -> str:
    reg = await client.post("/auth/register", json=REGISTER)
    return reg.json()["tokens"]["access_token"]


# ─── GET /billing/subscription ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_get_subscription_default_free(client: AsyncClient, db_session):
    from sqlalchemy import select

    from app.models.organisation import Organisation

    token = await get_admin_token(client)

    # End trial to test pure free plan
    result = await db_session.execute(select(Organisation))
    org = result.scalar_one()
    org.trial_used = True
    await db_session.commit()

    resp = await client.get(
        "/billing/subscription",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["plan"] == "free"
    assert body["limits"]["max_matters"] == 5
    assert body["limits"]["max_seats"] == 1
    assert body["features"]["drive_integration"] is False
    assert body["features"]["reports"] is False
    assert body["trial_active"] is False
    assert body["trial_days_remaining"] is None


@pytest.mark.asyncio
async def test_get_subscription_trial_days_remaining_is_server_computed(client: AsyncClient):
    """
    trial_days_remaining must come from the server's own clock, not the
    client's — a freshly registered org is 30 days into its trial window.
    """
    token = await get_admin_token(client)

    resp = await client.get(
        "/billing/subscription",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["trial_active"] is True
    assert body["trial_days_remaining"] == 30


# ─── POST /billing/checkout ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_checkout_pro_returns_authorization_url(client: AsyncClient):
    token = await get_admin_token(client)

    mock_response = MagicMock()
    mock_response.status = True
    mock_response.data = MagicMock(
        authorization_url="https://checkout.paystack.com/mock123",
        reference="ref_mock_123",
        access_code="acc_mock_456",
    )

    mock_cust_response = MagicMock()
    mock_cust_response.status = True
    mock_cust_response.data = MagicMock(customer_code="CUS_testcustomer")

    with patch(
        "pypaystack2.AsyncPaystackClient",
    ) as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.customers.create = AsyncMock(return_value=mock_cust_response)
        mock_instance.transactions.initialize = AsyncMock(return_value=mock_response)

        resp = await client.post(
            "/billing/checkout",
            json={"plan": "pro"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert "authorization_url" in body
    assert "reference" in body
    assert "checkout.paystack.com" in body["authorization_url"]

    # Verify callback_url and cancel_action include the admin billing hash route
    call_args = mock_instance.transactions.initialize.call_args[1]
    assert "/#/admin/billing" in call_args["callback_url"]
    assert "/#/admin/billing" in call_args["metadata"]["cancel_action"]
    customer_args = mock_instance.customers.create.call_args[1]
    assert customer_args["email"] == REGISTER["email"]
    assert customer_args["first_name"] == "Emeka"
    assert customer_args["last_name"] == "Obi"


@pytest.mark.asyncio
async def test_checkout_invalid_plan_rejected(client: AsyncClient):
    token = await get_admin_token(client)
    resp = await client.post(
        "/billing/checkout",
        json={"plan": "enterprise"},  # not a valid plan
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_checkout_requires_admin(client: AsyncClient):
    resp = await client.post("/billing/checkout", json={"plan": "pro"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_verify_checkout_updates_subscription(client: AsyncClient, db_session):
    from sqlalchemy import select

    from app.models.organisation import Organisation

    token = await get_admin_token(client)

    verify_response = MagicMock()
    verify_response.status = True
    verify_response.data = MagicMock(
        status="success",
        metadata={"plan": "agency"},
        customer=MagicMock(customer_code="CUS_verify123"),
    )
    verify_response.data.metadata["org_id"] = None

    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.transactions.verify = AsyncMock(return_value=verify_response)

        resp = await client.get(
            "/billing/verify",
            params={"reference": "ref_verify_123"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["verified"] is True
    assert body["plan"] == "agency"
    assert body["subscription"]["plan"] == "agency"

    result = await db_session.execute(select(Organisation))
    org = result.scalar_one()
    assert org.plan == "agency"
    assert org.paystack_customer_code == "CUS_verify123"
    assert org.trial_used is True

    # The payment is in billing history straight away, without waiting for the webhook
    history = await client.get("/billing/history", headers={"Authorization": f"Bearer {token}"})
    assert [row["reference"] for row in history.json()] == ["ref_verify_123"]
    assert history.json()[0]["plan"] == "agency"


@pytest.mark.asyncio
async def test_verify_checkout_amount_fallback_detects_plan(client: AsyncClient, db_session):
    """
    If a transaction has no usable metadata and no recognisable plan_code,
    verify_transaction should still detect the plan as a last resort by
    matching the charged amount against PLAN_FEATURES.
    """
    from sqlalchemy import select

    from app.models.organisation import Organisation

    token = await get_admin_token(client)

    verify_response = MagicMock()
    verify_response.status = True
    verify_response.data = MagicMock(
        status="success",
        metadata={},
        plan=None,
        amount=15000000,  # matches Professional's annual price exactly — the only signal present
        customer=MagicMock(customer_code="CUS_amountfallback"),
    )

    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.transactions.verify = AsyncMock(return_value=verify_response)

        resp = await client.get(
            "/billing/verify",
            params={"reference": "ref_amount_fallback"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["plan"] == "pro"

    result = await db_session.execute(select(Organisation))
    org = result.scalar_one()
    assert org.plan == "pro"
    assert org.billing_interval == "annually"
    assert org.paystack_customer_code == "CUS_amountfallback"
    assert org.trial_used is True


# ─── GET /billing/history ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_billing_history_empty_by_default(client: AsyncClient):
    token = await get_admin_token(client)
    resp = await client.get(
        "/billing/history",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_billing_history_populated_from_charge_success(client: AsyncClient, db_session):
    import asyncio
    import hashlib
    import hmac
    import json
    from contextlib import asynccontextmanager

    from app.core.config import settings

    reg = await client.post(
        "/auth/register", json={**REGISTER, "email": "history@billingtest.ng", "org_name": "History Org"}
    )
    token = reg.json()["tokens"]["access_token"]
    org_id = reg.json()["organisation"]["id"]

    payload = json.dumps(
        {
            "event": "charge.success",
            "data": {
                "reference": "ref_history_test",
                "amount": 500000,
                "paid_at": "2026-02-01T09:00:00.000Z",
                "metadata": {"org_id": org_id, "plan": "pro"},
            },
        }
    ).encode()
    sig = hmac.new(settings.paystack_secret_key.encode(), payload, hashlib.sha512).hexdigest()

    @asynccontextmanager
    async def override_session_local():
        yield db_session

    with patch("app.api.webhooks.AsyncSessionLocal", side_effect=override_session_local):
        resp = await client.post(
            "/webhooks/paystack",
            content=payload,
            headers={"Content-Type": "application/json", "x-paystack-signature": sig},
        )
    assert resp.status_code == 200
    await asyncio.sleep(0.1)

    resp = await client.get(
        "/billing/history",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["reference"] == "ref_history_test"
    assert body[0]["plan"] == "pro"
    assert body[0]["amount_ngn"] == 5000


# ─── POST /billing/cancel ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_cancel_subscription_without_subscription_rejected(client: AsyncClient):
    token = await get_admin_token(client)
    resp = await client.post(
        "/billing/cancel",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_cancel_subscription_downgrades_to_free(client: AsyncClient, db_session):
    from sqlalchemy import select

    from app.models.organisation import Organisation

    reg = await client.post(
        "/auth/register", json={**REGISTER, "email": "cancel@billingtest.ng", "org_name": "Cancel Org"}
    )
    token = reg.json()["tokens"]["access_token"]
    org_id = reg.json()["organisation"]["id"]

    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    org = result.scalar_one()
    org.plan = "pro"
    org.paystack_customer_code = "CUS_canceltest"
    org.paystack_subscription_code = "SUB_canceltest"
    org.paystack_subscription_email_token = "EMTOK_canceltest"
    await db_session.commit()

    mock_response = MagicMock()
    mock_response.status = True

    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.subscriptions.disable = AsyncMock(return_value=mock_response)

        resp = await client.post(
            "/billing/cancel",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["cancelled"] is True
    assert body["plan"] == "free"
    mock_instance.subscriptions.disable.assert_awaited_once_with(code="SUB_canceltest", token="EMTOK_canceltest")

    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    org = result.scalar_one()
    assert org.plan == "free"
    assert org.paystack_subscription_code is None
    assert org.paystack_subscription_email_token is None


# ─── Paystack webhook ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_webhook_invalid_signature_rejected(client: AsyncClient):
    resp = await client.post(
        "/webhooks/paystack",
        content=b'{"event":"charge.success","data":{}}',
        headers={
            "Content-Type": "application/json",
            "x-paystack-signature": "invalidsignature",
        },
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_webhook_charge_success_activates_plan(client: AsyncClient, db_session):
    import hashlib
    import hmac
    import json

    from sqlalchemy import select

    from app.models.organisation import Organisation

    reg = await client.post(
        "/auth/register", json={**REGISTER, "email": "webhook@billingtest.ng", "org_name": "Webhook Org"}
    )
    org_id = reg.json()["organisation"]["id"]

    payload = json.dumps(
        {
            "event": "charge.success",
            "data": {
                "reference": "ref_charge_success_test",
                "amount": 500000,
                "paid_at": "2026-01-15T10:00:00.000Z",
                "metadata": {"org_id": org_id, "plan": "pro"},
            },
        }
    ).encode()

    # Sign with the test secret key from settings
    from app.core.config import settings

    sig = hmac.new(
        settings.paystack_secret_key.encode(),
        payload,
        hashlib.sha512,
    ).hexdigest()

    from contextlib import asynccontextmanager
    from unittest.mock import patch

    @asynccontextmanager
    async def override_session_local():
        yield db_session

    with patch("app.api.webhooks.AsyncSessionLocal", side_effect=override_session_local):
        resp = await client.post(
            "/webhooks/paystack",
            content=payload,
            headers={
                "Content-Type": "application/json",
                "x-paystack-signature": sig,
            },
        )
    assert resp.status_code == 200

    # Give the background task time to run
    import asyncio

    await asyncio.sleep(0.1)

    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    org = result.scalar_one()
    assert org.plan == "pro"

    # Retried webhook delivery (same reference) must be a no-op, not a
    # duplicate ledger row or a second "plan upgraded" notification.
    with patch("app.api.webhooks.AsyncSessionLocal", side_effect=override_session_local):
        resp = await client.post(
            "/webhooks/paystack",
            content=payload,
            headers={
                "Content-Type": "application/json",
                "x-paystack-signature": sig,
            },
        )
    assert resp.status_code == 200
    await asyncio.sleep(0.1)

    from app.models.billing_transaction import BillingTransaction

    result = await db_session.execute(select(BillingTransaction).where(BillingTransaction.organisation_id == org_id))
    assert len(result.scalars().all()) == 1


@pytest.mark.asyncio
async def test_webhook_stale_disable_does_not_undo_plan_switch(client: AsyncClient, db_session):
    """
    Upgrading pro -> agency disables the old subscription while creating a new
    one. If the disable event for the OLD subscription arrives after the
    create event for the NEW one, it must not downgrade an org that just
    upgraded — only a disable event matching the org's current subscription
    code should downgrade it.
    """
    import asyncio
    import hashlib
    import hmac
    import json
    from contextlib import asynccontextmanager
    from unittest.mock import patch

    from sqlalchemy import select

    from app.core.config import settings
    from app.models.organisation import Organisation

    reg = await client.post(
        "/auth/register", json={**REGISTER, "email": "planswitch@billingtest.ng", "org_name": "Plan Switch Org"}
    )
    org_id = reg.json()["organisation"]["id"]

    async def send_webhook(event: str, data: dict) -> None:
        payload = json.dumps({"event": event, "data": data}).encode()
        sig = hmac.new(settings.paystack_secret_key.encode(), payload, hashlib.sha512).hexdigest()

        @asynccontextmanager
        async def override_session_local():
            yield db_session

        with patch("app.api.webhooks.AsyncSessionLocal", side_effect=override_session_local):
            resp = await client.post(
                "/webhooks/paystack",
                content=payload,
                headers={"Content-Type": "application/json", "x-paystack-signature": sig},
            )
        assert resp.status_code == 200
        await asyncio.sleep(0.1)

    customer_code = "CUS_planswitch_test"

    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    org = result.scalar_one()
    org.paystack_customer_code = customer_code
    await db_session.commit()

    # Subscribes to Pro
    await send_webhook(
        "subscription.create",
        {
            "customer": {"customer_code": customer_code},
            "plan": {"plan_code": "PLN_pro_monthly"},
            "subscription_code": "SUB_pro_old",
        },
    )
    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    assert result.scalar_one().plan == "pro"

    # Upgrades to Agency — Paystack creates a new subscription
    await send_webhook(
        "subscription.create",
        {
            "customer": {"customer_code": customer_code},
            "plan": {"plan_code": "PLN_agency_monthly"},
            "subscription_code": "SUB_agency_new",
        },
    )
    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    assert result.scalar_one().plan == "agency"

    # The old Pro subscription's disable event arrives late — must NOT downgrade
    await send_webhook(
        "subscription.disable",
        {
            "customer": {"customer_code": customer_code},
            "subscription_code": "SUB_pro_old",
        },
    )
    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    assert result.scalar_one().plan == "agency"

    # The CURRENT subscription is genuinely disabled — this one should downgrade
    await send_webhook(
        "subscription.disable",
        {
            "customer": {"customer_code": customer_code},
            "subscription_code": "SUB_agency_new",
        },
    )
    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    assert result.scalar_one().plan == "free"


# ─── Plan limit enforcement ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_matter_limit_enforced_on_free_plan(client: AsyncClient, db_session):
    from sqlalchemy import select

    from app.models.organisation import Organisation

    """Free plan allows max 5 matters — 6th should return 402."""
    reg = await client.post(
        "/auth/register", json={**REGISTER, "email": "limit@billingtest.ng", "org_name": "Limit Org"}
    )
    token = reg.json()["tokens"]["access_token"]
    org_id = reg.json()["organisation"]["id"]

    # End trial
    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    org = result.scalar_one()
    org.trial_used = True
    await db_session.commit()

    headers = {"Authorization": f"Bearer {token}"}

    cl = await client.post("/clients/", json={"name": "Limit Client"}, headers=headers)
    client_id = cl.json()["id"]

    for i in range(5):
        resp = await client.post(
            "/matters/",
            json={
                "title": f"Matter {i+1}",
                "matter_type": "advisory",
                "client_id": client_id,
            },
            headers=headers,
        )
        assert resp.status_code == 201

    # 6th matter should be blocked
    resp = await client.post(
        "/matters/",
        json={
            "title": "Over limit matter",
            "matter_type": "advisory",
            "client_id": client_id,
        },
        headers=headers,
    )
    assert resp.status_code == 402
    assert "upgrade" in resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_drive_integration_blocked_after_downgrade(client: AsyncClient, db_session, monkeypatch):
    """
    Drive/Gmail endpoints must re-check billing on every call, not just at the
    initial Google connect step — an org that connected while on a paid/trial
    plan and is later downgraded should lose access, not keep it forever.
    """
    from unittest.mock import MagicMock

    from sqlalchemy import select

    from app.core.config import settings
    from app.core.deps import get_google_credentials
    from app.main import app
    from app.models.organisation import Organisation

    # The inbox endpoint is behind GMAIL_ENABLED; switch it on to test the billing gate.
    monkeypatch.setattr(settings, "gmail_enabled", True)

    reg = await client.post(
        "/auth/register", json={**REGISTER, "email": "drivegate@billingtest.ng", "org_name": "Drive Gate Org"}
    )
    token = reg.json()["tokens"]["access_token"]
    org_id = reg.json()["organisation"]["id"]
    headers = {"Authorization": f"Bearer {token}"}

    # Pretend Google is already connected (bypasses the separate "not connected" 400)
    app.dependency_overrides[get_google_credentials] = lambda: MagicMock()
    try:
        # End the trial — org falls back to the free plan, which has drive_integration=False
        result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
        org = result.scalar_one()
        org.trial_used = True
        await db_session.commit()

        resp = await client.get("/matters/00000000-0000-0000-0000-000000000000/inbox", headers=headers)
        assert resp.status_code == 402
        assert "upgrade" in resp.json()["detail"].lower()
    finally:
        app.dependency_overrides.pop(get_google_credentials, None)


@pytest.mark.asyncio
async def test_seat_limit_enforced_on_free_plan(client: AsyncClient, db_session):
    from sqlalchemy import select

    from app.models.organisation import Organisation

    """Free plan allows 1 seat — inviting a second member should return 402."""
    reg = await client.post("/auth/register", json={**REGISTER, "email": "seat@billingtest.ng", "org_name": "Seat Org"})
    token = reg.json()["tokens"]["access_token"]
    org_id = reg.json()["organisation"]["id"]

    # End trial
    result = await db_session.execute(select(Organisation).where(Organisation.id == org_id))
    org = result.scalar_one()
    org.trial_used = True
    await db_session.commit()

    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.post(
        "/auth/invite",
        json={
            "email": "second@seattest.ng",
            "full_name": "Second User",
            "role": "member",
        },
        headers=headers,
    )
    assert resp.status_code == 402
    assert "upgrade" in resp.json()["detail"].lower()


# ─── Price list, annual billing, renewals, grace periods, trial reminders ────


async def _send_paystack_webhook(client: AsyncClient, db_session, event: str, data: dict) -> None:
    import asyncio
    import hashlib
    import hmac
    import json
    from contextlib import asynccontextmanager

    from app.core.config import settings

    payload = json.dumps({"event": event, "data": data}).encode()
    sig = hmac.new(settings.paystack_secret_key.encode(), payload, hashlib.sha512).hexdigest()

    @asynccontextmanager
    async def override_session_local():
        yield db_session

    with patch("app.api.webhooks.AsyncSessionLocal", side_effect=override_session_local):
        resp = await client.post(
            "/webhooks/paystack",
            content=payload,
            headers={"Content-Type": "application/json", "x-paystack-signature": sig},
        )
    assert resp.status_code == 200
    await asyncio.sleep(0.1)


async def _register_org(client: AsyncClient, email: str, org_name: str) -> tuple[str, str]:
    reg = await client.post("/auth/register", json={**REGISTER, "email": email, "org_name": org_name})
    return reg.json()["tokens"]["access_token"], reg.json()["organisation"]["id"]


def test_price_list_matches_frontend_catalogue():
    """frontend/src/lib/plans.json must show exactly what the backend charges."""
    import json
    from pathlib import Path

    from app.services.billing_service import PLAN_FEATURES

    catalogue_path = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "plans.json"
    if not catalogue_path.exists():
        pytest.skip("frontend not checked out next to backend")
    catalogue = {p["id"]: p for p in json.loads(catalogue_path.read_text())["plans"]}

    assert set(catalogue) == {"free", "solo", "pro", "firm", "agency"}
    for plan_id, entry in catalogue.items():
        backend = PLAN_FEATURES[plan_id]
        assert entry["name"] == backend["name"], plan_id
        assert entry["monthly_kobo"] == backend["prices_kobo"]["monthly"], plan_id
        assert entry["annual_kobo"] == backend["prices_kobo"]["annually"], plan_id
        assert entry["max_seats"] == backend["max_seats"], plan_id
        assert entry["max_matters"] == backend["max_matters"], plan_id


def test_annual_price_is_ten_months():
    from app.services.billing_service import PAID_PLANS, price_kobo

    for plan in PAID_PLANS:
        assert price_kobo(plan, "annually") == price_kobo(plan, "monthly") * 10


@pytest.mark.asyncio
async def test_checkout_annual_uses_annual_plan_code_and_price(client: AsyncClient, db_session):
    from sqlalchemy import select

    from app.models.organisation import Organisation

    token = await get_admin_token(client)
    # After the trial: checkout starts a plan subscription straight away
    org = (await db_session.execute(select(Organisation))).scalar_one()
    org.trial_used = True
    await db_session.commit()
    init_response = MagicMock(status=True)
    init_response.data = MagicMock(
        authorization_url="https://checkout.paystack.com/annual", reference="ref_annual", access_code="acc"
    )
    cust_response = MagicMock(status=True)
    cust_response.data = MagicMock(customer_code="CUS_annual")

    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.customers.create = AsyncMock(return_value=cust_response)
        mock_instance.transactions.initialize = AsyncMock(return_value=init_response)
        resp = await client.post(
            "/billing/checkout",
            json={"plan": "firm", "interval": "annually"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    assert resp.json()["amount_kobo"] == 40_000_000
    kwargs = mock_instance.transactions.initialize.call_args[1]
    assert kwargs["plan"] == "PLN_firm_annual"
    assert kwargs["amount"] == 40_000_000
    assert kwargs["metadata"]["interval"] == "annually"
    assert kwargs["metadata"]["plan"] == "firm"


@pytest.mark.asyncio
async def test_checkout_unconfigured_plan_code_explains_itself(client: AsyncClient, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "paystack_agency_annual_plan_code", "")
    token = await get_admin_token(client)
    cust_response = MagicMock(status=True)
    cust_response.data = MagicMock(customer_code="CUS_unconfigured")
    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        MockClient.return_value.customers.create = AsyncMock(return_value=cust_response)
        resp = await client.post(
            "/billing/checkout",
            json={"plan": "agency", "interval": "annually"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 503
    assert "Chambers (annually) billing is not set up yet" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_renewal_charge_without_metadata_is_recorded(client: AsyncClient, db_session):
    """Paystack's renewal charges carry no checkout metadata; match them by customer and plan code."""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models.organisation import Organisation

    token, org_id = await _register_org(client, "renewal@billingtest.ng", "Renewal Org")
    org = (await db_session.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one()
    org.paystack_customer_code = "CUS_renewal"
    org.plan = "pro"
    org.billing_interval = "monthly"
    org.trial_used = True
    await db_session.commit()

    await _send_paystack_webhook(
        client,
        db_session,
        "charge.success",
        {
            "reference": "ref_renewal_feb",
            "amount": 1_500_000,
            "paid_at": "2027-02-01T09:00:00.000Z",
            "metadata": "",
            "customer": {"customer_code": "CUS_renewal"},
            "plan": {"plan_code": "PLN_pro_monthly"},
        },
    )

    history = (await client.get("/billing/history", headers={"Authorization": f"Bearer {token}"})).json()
    assert [h["reference"] for h in history] == ["ref_renewal_feb"]
    assert history[0]["billing_interval"] == "monthly"
    assert history[0]["plan_name"] == "Professional"

    await db_session.refresh(org)
    assert org.current_period_end == datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_failed_renewal_keeps_plan_for_grace_period_then_free(client: AsyncClient, db_session):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from app.models.organisation import Organisation

    token, org_id = await _register_org(client, "graceful@billingtest.ng", "Grace Org")
    org = (await db_session.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one()
    org.paystack_customer_code = "CUS_grace"
    org.paystack_subscription_code = "SUB_grace"
    org.plan = "firm"
    org.billing_interval = "monthly"
    org.trial_used = True
    await db_session.commit()

    with patch("app.services.email_service.send_payment_failed_email", new=AsyncMock()) as sent:
        await _send_paystack_webhook(
            client,
            db_session,
            "invoice.payment_failed",
            {"customer": {"customer_code": "CUS_grace"}, "subscription": {"subscription_code": "SUB_grace"}},
        )
    assert sent.await_count == 1  # the registering admin

    body = (await client.get("/billing/subscription", headers={"Authorization": f"Bearer {token}"})).json()
    assert body["effective_plan"] == "firm"
    assert body["plan_expiry_reason"] == "payment_failed"
    expires = datetime.fromisoformat(body["plan_expires_at"])
    assert timedelta(days=6) < expires - datetime.now(timezone.utc) <= timedelta(days=7)

    # Grace period runs out
    await db_session.refresh(org)
    org.plan_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.commit()
    body = (await client.get("/billing/subscription", headers={"Authorization": f"Bearer {token}"})).json()
    assert body["effective_plan"] == "free"
    assert body["plan"] == "free"
    assert body["limits"]["max_seats"] == 1

    # A successful payment restores the plan and clears the expiry
    await _send_paystack_webhook(
        client,
        db_session,
        "charge.success",
        {
            "reference": "ref_grace_recovered",
            "amount": 4_000_000,
            "paid_at": datetime.now(timezone.utc).isoformat(),
            "customer": {"customer_code": "CUS_grace"},
            "plan": {"plan_code": "PLN_firm_monthly"},
        },
    )
    body = (await client.get("/billing/subscription", headers={"Authorization": f"Bearer {token}"})).json()
    assert body["effective_plan"] == "firm"
    assert body["plan_expires_at"] is None


@pytest.mark.asyncio
async def test_cancel_keeps_plan_until_paid_period_ends(client: AsyncClient, db_session):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from app.models.organisation import Organisation

    token, org_id = await _register_org(client, "cancelperiod@billingtest.ng", "Cancel Period Org")
    period_end = datetime.now(timezone.utc) + timedelta(days=20)
    org = (await db_session.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one()
    org.plan = "agency"
    org.billing_interval = "annually"
    org.trial_used = True
    org.current_period_end = period_end
    org.paystack_customer_code = "CUS_cancelperiod"
    org.paystack_subscription_code = "SUB_cancelperiod"
    org.paystack_subscription_email_token = "EMTOK_cancelperiod"
    await db_session.commit()

    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        MockClient.return_value.subscriptions.disable = AsyncMock(return_value=MagicMock(status=True))
        resp = await client.post("/billing/cancel", headers={"Authorization": f"Bearer {token}"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["plan"] == "agency"
    assert datetime.fromisoformat(body["access_until"]) == period_end

    sub = (await client.get("/billing/subscription", headers={"Authorization": f"Bearer {token}"})).json()
    assert sub["effective_plan"] == "agency"
    assert sub["plan_expiry_reason"] == "cancelled"
    assert sub["can_cancel"] is False


@pytest.mark.asyncio
async def test_subscription_reports_usage_and_over_limit(client: AsyncClient, db_session):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from app.models.organisation import Organisation

    token, org_id = await _register_org(client, "overlimit@billingtest.ng", "Over Limit Org")
    org = (await db_session.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one()
    org.trial_ends_at = datetime.now(timezone.utc) - timedelta(days=1)  # trial over, now on Free
    await db_session.commit()

    body = (await client.get("/billing/subscription", headers={"Authorization": f"Bearer {token}"})).json()
    assert body["usage"] == {"seats": 1, "active_matters": 0}
    assert body["over_limit"] == {"seats": False, "matters": False}


@pytest.mark.asyncio
async def test_trial_ending_reminders_go_out_7_days_and_1_day_before(client: AsyncClient, db_session):
    from contextlib import asynccontextmanager
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from app.models.organisation import Organisation
    from app.workers import tasks

    now = datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc)
    _, seven_id = await _register_org(client, "seven@billingtest.ng", "Seven Days Org")
    _, three_id = await _register_org(client, "three@billingtest.ng", "Three Days Org")
    for org_id, days in ((seven_id, 7), (three_id, 3)):
        org = (await db_session.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one()
        org.trial_ends_at = now + timedelta(days=days)
        org.trial_used = False
    await db_session.commit()

    @asynccontextmanager
    async def fake_worker_session():
        yield db_session

    with patch("app.core.database.worker_session", new=fake_worker_session), patch(
        "app.services.email_service.send_trial_ending_email", new=AsyncMock()
    ) as sent:
        reminded = await tasks._send_trial_ending_emails(now=now)

    assert reminded == 1
    assert sent.await_count == 1
    assert sent.await_args.kwargs["to"] == "seven@billingtest.ng"
    assert sent.await_args.kwargs["days_left"] == 7


def test_solo_plan_is_one_seat_twenty_matters_with_professional_features():
    from app.services.billing_service import PLAN_FEATURES, plan_code_for, plan_for_code, price_kobo

    solo, pro = PLAN_FEATURES["solo"], PLAN_FEATURES["pro"]
    assert (solo["max_seats"], solo["max_matters"]) == (1, 20)
    assert price_kobo("solo", "monthly") == 500_000
    assert price_kobo("solo", "annually") == 5_000_000
    for feature in ("drive_integration", "reports", "mfa", "advanced_tasks", "api_access"):
        assert solo[feature] == pro[feature], feature
    assert plan_for_code(plan_code_for("solo", "annually")) == ("solo", "annually")


@pytest.mark.asyncio
async def test_switching_plan_disables_the_old_paystack_subscription(client: AsyncClient, db_session):
    """Paystack keeps the old subscription charging after a switch, so we must disable it."""
    import hashlib
    import hmac
    import json
    from contextlib import asynccontextmanager

    from sqlalchemy import select

    from app.core.config import settings
    from app.models.organisation import Organisation

    reg = await client.post(
        "/auth/register", json={**REGISTER, "email": "switchdisable@billingtest.ng", "org_name": "Switch Org"}
    )
    org_id = reg.json()["organisation"]["id"]
    org = (await db_session.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one()
    org.plan = "pro"
    org.billing_interval = "monthly"
    org.paystack_customer_code = "CUS_switchdisable"
    org.paystack_subscription_code = "SUB_pro_monthly_old"
    org.paystack_subscription_email_token = "EMTOK_old"
    await db_session.commit()

    payload = json.dumps(
        {
            "event": "subscription.create",
            "data": {
                "customer": {"customer_code": "CUS_switchdisable"},
                "plan": {"plan_code": "PLN_pro_annual"},
                "subscription_code": "SUB_pro_annual_new",
                "email_token": "EMTOK_new",
            },
        }
    ).encode()
    sig = hmac.new(settings.paystack_secret_key.encode(), payload, hashlib.sha512).hexdigest()

    @asynccontextmanager
    async def override_session_local():
        yield db_session

    ok = MagicMock()
    ok.status = True
    with (
        patch("pypaystack2.AsyncPaystackClient") as MockClient,
        patch("app.api.webhooks.AsyncSessionLocal", side_effect=override_session_local),
    ):
        MockClient.return_value.subscriptions.disable = AsyncMock(return_value=ok)
        resp = await client.post(
            "/webhooks/paystack",
            content=payload,
            headers={"Content-Type": "application/json", "x-paystack-signature": sig},
        )
        assert resp.status_code == 200
        MockClient.return_value.subscriptions.disable.assert_awaited_once_with(
            code="SUB_pro_monthly_old", token="EMTOK_old"
        )

    await db_session.refresh(org)
    assert (org.plan, org.billing_interval) == ("pro", "annually")
    assert org.paystack_subscription_code == "SUB_pro_annual_new"
    assert org.paystack_subscription_email_token == "EMTOK_new"


@pytest.mark.asyncio
async def test_verify_uses_payment_already_recorded_by_webhook(client: AsyncClient, db_session):
    """If Paystack's verify data doesn't name the plan, use the row charge.success already recorded."""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models.billing_transaction import BillingTransaction
    from app.models.organisation import Organisation

    token = await get_admin_token(client)
    org = (await db_session.execute(select(Organisation))).scalar_one()
    db_session.add(
        BillingTransaction(
            organisation_id=org.id,
            paystack_reference="ref_from_webhook",
            plan="firm",
            billing_interval="annually",
            amount_kobo=40_000_000,
            status="success",
            paid_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()

    verify_response = MagicMock()
    verify_response.status = True
    verify_response.data = {"status": "success", "metadata": None, "plan": None, "amount": 123, "customer": {}}

    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        MockClient.return_value.transactions.verify = AsyncMock(return_value=verify_response)
        resp = await client.get(
            "/billing/verify", params={"reference": "ref_from_webhook"}, headers={"Authorization": f"Bearer {token}"}
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["plan"] == "firm"
    assert resp.json()["subscription"]["billing_interval"] == "annually"
    history = (await client.get("/billing/history", headers={"Authorization": f"Bearer {token}"})).json()
    assert len(history) == 1


@pytest.mark.asyncio
async def test_verify_reads_raw_json_when_sdk_model_fails(client: AsyncClient, db_session):
    """pypaystack2 returns data=None for subscription charges; verify must use response.raw."""
    token = await get_admin_token(client)
    verify_response = MagicMock()
    verify_response.status = True
    verify_response.data = None
    verify_response.raw = {
        "status": True,
        "data": {
            "status": "success",
            "reference": "ref_raw_only",
            "amount": 500_000,
            "metadata": {"plan": "solo", "interval": "monthly"},
            "plan": {"plan_code": "PLN_solo_monthly"},
            "customer": {"customer_code": "CUS_raw"},
            "paid_at": "2026-12-07T04:13:50.000Z",
        },
    }
    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        MockClient.return_value.transactions.verify = AsyncMock(return_value=verify_response)
        resp = await client.get(
            "/billing/verify", params={"reference": "ref_raw_only"}, headers={"Authorization": f"Bearer {token}"}
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["plan"] == "solo"


# ─── Paying during the trial: billing starts when the trial ends ──────────────


@pytest.mark.asyncio
async def test_checkout_during_trial_takes_card_payment_without_plan(client: AsyncClient):
    """A trial firm pays a one-off card charge; the subscription comes later, so no trial days are lost."""
    token = await get_admin_token(client)
    init_response = MagicMock(status=True)
    init_response.data = MagicMock(
        authorization_url="https://checkout.paystack.com/t", reference="ref_t", access_code="a"
    )
    cust_response = MagicMock(status=True)
    cust_response.data = MagicMock(customer_code="CUS_trial")

    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.customers.create = AsyncMock(return_value=cust_response)
        mock_instance.transactions.initialize = AsyncMock(return_value=init_response)
        resp = await client.post(
            "/billing/checkout",
            json={"plan": "pro", "interval": "monthly"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    assert resp.json()["starts_at"]
    kwargs = mock_instance.transactions.initialize.call_args[1]
    assert "plan" not in kwargs
    assert kwargs["amount"] == 1_500_000
    assert [str(c) for c in kwargs["channels"]] == ["card"]
    assert kwargs["metadata"]["starts_at"] == resp.json()["starts_at"]


@pytest.mark.asyncio
async def test_verify_during_trial_books_plan_from_trial_end(client: AsyncClient, db_session):
    from datetime import datetime

    from sqlalchemy import select

    from app.models.organisation import Organisation
    from app.services.billing_service import period_end_after

    token = await get_admin_token(client)
    org = (await db_session.execute(select(Organisation))).scalar_one()
    trial_ends = org.trial_ends_at
    starts_at = trial_ends.isoformat()

    verify_response = MagicMock(status=True)
    verify_response.raw = {
        "data": {
            "status": "success",
            "amount": 1_500_000,
            "paid_at": "2026-12-09T10:00:00.000Z",
            "metadata": {"org_id": str(org.id), "plan": "pro", "interval": "monthly", "starts_at": starts_at},
            "customer": {"customer_code": "CUS_trialpay"},
            "authorization": {"authorization_code": "AUTH_reusable"},
        }
    }
    sub_response = MagicMock(status=True)
    sub_response.raw = {"data": {"subscription_code": "SUB_later", "email_token": "tok_later"}}

    with patch("pypaystack2.AsyncPaystackClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.transactions.verify = AsyncMock(return_value=verify_response)
        mock_instance.subscriptions.create = AsyncMock(return_value=sub_response)
        resp = await client.get(
            "/billing/verify", params={"reference": "ref_trialpay"}, headers={"Authorization": f"Bearer {token}"}
        )
        # The same payment arriving again (webhook or a second verify) must not book a second subscription
        resp2 = await client.get(
            "/billing/verify", params={"reference": "ref_trialpay"}, headers={"Authorization": f"Bearer {token}"}
        )

    assert resp.status_code == 200 and resp2.status_code == 200
    expected_end = period_end_after(datetime.fromisoformat(starts_at), "monthly")
    assert mock_instance.subscriptions.create.await_count == 1
    sub_kwargs = mock_instance.subscriptions.create.call_args[1]
    assert sub_kwargs["customer"] == "CUS_trialpay"
    assert sub_kwargs["plan"] == "PLN_pro_monthly"
    assert sub_kwargs["authorization"] == "AUTH_reusable"
    assert sub_kwargs["start_date"] == expected_end.isoformat()

    body = resp.json()["subscription"]
    assert body["plan"] == "pro"
    assert body["effective_plan"] == "trial"  # every trial feature until the trial ends
    assert body["trial_active"] is True
    assert body["can_cancel"] is True

    await db_session.refresh(org)
    assert org.trial_used is False
    assert org.paystack_subscription_code == "SUB_later"
    assert org.current_period_end.replace(tzinfo=expected_end.tzinfo) == expected_end


@pytest.mark.asyncio
async def test_subscription_create_webhook_keeps_trial(client: AsyncClient, db_session):
    """subscription.create for a plan booked during the trial must not end the trial early."""
    from sqlalchemy import select

    from app.models.organisation import Organisation
    from app.services.billing_service import BillingService

    await get_admin_token(client)
    org = (await db_session.execute(select(Organisation))).scalar_one()
    org.paystack_customer_code = "CUS_keep"
    await db_session.commit()

    await BillingService(db_session).handle_subscription_create(
        {
            "customer": {"customer_code": "CUS_keep"},
            "plan": {"plan_code": "PLN_firm_monthly"},
            "subscription_code": "SUB_keep",
            "email_token": "tok_keep",
        }
    )
    await db_session.refresh(org)
    assert org.plan == "firm"
    assert org.trial_used is False
