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
from playwright.sync_api import Error as PlaywrightError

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

    # The hosted checkout loads the transaction from Paystack's API; keep every
    # amount it reports, and read the text of every frame as a fallback.
    api_amounts: set[int] = set()
    seen_urls: list[str] = []

    def on_response(response):
        if "paystack" not in response.url or response.request.resource_type not in ("xhr", "fetch"):
            return
        seen_urls.append(f"{response.status} {response.url[:120]}")
        try:
            data = response.json()
        except Exception:
            return
        _collect_amounts(data, api_amounts)

    page.on("response", on_response)
    page.goto(body["authorization_url"], wait_until="domcontentloaded", timeout=60_000)

    amount = re.compile(r"(?:NGN|₦)\s?([\d,]+)")
    shown: set[str] = set()
    for _ in range(20):
        for frame in page.frames:
            try:
                shown |= {m.group(1) for m in amount.finditer(frame.inner_text("body", timeout=2_000))}
            except PlaywrightError:
                pass
        if expected in shown or body["amount_kobo"] in api_amounts:
            break
        page.wait_for_timeout(1_500)

    from_api = sorted(_naira(a) for a in api_amounts)
    print(f"{plan}/{interval}: app price NGN {expected}; Paystack page shows {sorted(shown)}, API amounts {from_api}")
    if expected not in shown and body["amount_kobo"] not in api_amounts:
        print("Paystack calls:", seen_urls)
        for frame in page.frames:
            print("Frame:", frame.url)
        print("Page text:", page.inner_text("body")[:1000])
    assert expected in shown or expected in from_api, (
        f"{plan}/{interval}: Paystack plan charges {sorted(shown) or from_api}, app price is NGN {expected}. "
        f"Check PAYSTACK_{plan.upper()}{'_ANNUAL' if interval == 'annually' else ''}_PLAN_CODE on staging."
    )


def _collect_amounts(data, out: set[int]) -> None:
    """Every integer under an "amount" key anywhere in a JSON value."""
    if isinstance(data, dict):
        for key, value in data.items():
            if key == "amount" and isinstance(value, int):
                out.add(value)
            else:
                _collect_amounts(value, out)
    elif isinstance(data, list):
        for item in data:
            _collect_amounts(item, out)
