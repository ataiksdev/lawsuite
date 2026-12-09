"""
Checks that every paid plan and interval can start a Paystack checkout on
staging (Paystack TEST mode).

The backend sends the plan code to Paystack's transaction/initialize, which
rejects an unknown plan code, so a 200 here means the code for that plan and
interval is set and exists in the Paystack test account. A missing code gives
503 and an unknown one gives 502.

It does not open Paystack's hosted checkout page: that page sits behind a
Cloudflare bot check that headless CI browsers can't pass. Nothing is paid.
"""

import os
import secrets

import pytest
from playwright.sync_api import APIRequestContext, Playwright

API = os.environ.get("STAGING_API_URL", "https://lawmate-staging-api.onrender.com").rstrip("/")

PLANS = ["solo", "pro", "firm", "agency"]
INTERVALS = ["monthly", "annually"]


@pytest.fixture(scope="module")
def admin(playwright: Playwright) -> APIRequestContext:
    ctx = playwright.request.new_context(base_url=API, timeout=90_000)
    health = ctx.get("/health")
    assert health.ok, f"staging API not healthy: {health.status}"
    assert health.json().get("env") == "staging", "refusing to run billing e2e outside staging"

    suffix = secrets.token_hex(4)
    reg = ctx.post(
        "/auth/register",
        data={
            "org_name": f"E2E Plans {suffix}",
            "full_name": "E2E Plans",
            "email": f"e2e.plans+{suffix}@example.com",
            "password": f"E2e-{secrets.token_urlsafe(9)}9A",
        },
    )
    assert reg.ok, reg.text()
    token = reg.json()["tokens"]["access_token"]
    ctx.dispose()

    authed = playwright.request.new_context(
        base_url=API, timeout=90_000, extra_http_headers={"Authorization": f"Bearer {token}"}
    )
    yield authed
    authed.dispose()


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("plan", PLANS)
def test_plan_checkout_starts(admin: APIRequestContext, plan: str, interval: str):
    res = admin.post("/billing/checkout", data={"plan": plan, "interval": interval})
    var = f"PAYSTACK_{plan.upper()}{'_ANNUAL' if interval == 'annually' else ''}_PLAN_CODE"
    assert res.ok, f"{plan}/{interval}: checkout -> {res.status}: {res.text()[:300]} (check {var} on staging)"
    body = res.json()
    assert body["authorization_url"].startswith("https://"), body
    assert body["access_code"], body
    assert body["interval"] == interval, body
    print(f"{plan}/{interval}: Paystack accepted the plan code, app price NGN {body['amount_kobo'] // 100:,}")
