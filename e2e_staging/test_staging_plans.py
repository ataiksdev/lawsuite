"""
Checks that every paid plan and interval can start a Paystack checkout on
staging (Paystack TEST mode), and that the Paystack plan behind each one
charges the price the app shows.

Paystack ignores the amount we send when a plan code is given and charges the
plan's own amount, so the hosted checkout page shows what the plan code really
costs. A missing code gives 503, an unknown code gives 502, and a code from the
wrong slot (say the monthly code in the annual variable) shows the wrong amount.

Nothing is paid: each checkout is opened and left unpaid.
"""

import os
import re
import secrets

import pytest
from playwright.sync_api import APIRequestContext, Page, Playwright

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


def _naira(kobo: int) -> str:
    return f"{kobo // 100:,}"


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("plan", PLANS)
def test_plan_checkout_resolves_with_matching_price(admin: APIRequestContext, page: Page, plan: str, interval: str):
    res = admin.post("/billing/checkout", data={"plan": plan, "interval": interval})
    assert res.ok, f"{plan}/{interval}: checkout -> {res.status}: {res.text()[:300]}"
    body = res.json()
    assert body["authorization_url"].startswith("https://"), body
    assert body["access_code"], body

    expected = _naira(body["amount_kobo"])
    page.goto(body["authorization_url"], wait_until="domcontentloaded")
    amount = re.compile(r"(?:NGN|₦)\s?([\d,]+)")
    page.wait_for_function(
        "re => new RegExp(re).test(document.body.innerText)", arg=amount.pattern, timeout=60_000
    )
    text = page.inner_text("body")
    shown = sorted({m.group(1) for m in amount.finditer(text)})
    print(f"{plan}/{interval}: app price NGN {expected}, Paystack checkout shows {shown}")
    assert expected in shown, (
        f"{plan}/{interval}: Paystack plan charges {shown}, app price is NGN {expected}. "
        f"Check PAYSTACK_{plan.upper()}{'_ANNUAL' if interval == 'annually' else ''}_PLAN_CODE on staging."
    )
