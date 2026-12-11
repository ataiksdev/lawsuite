"""
End-to-end billing check against the staging deployment (Paystack TEST mode).

Signs up a throwaway firm, pays for Professional monthly with Paystack's test
"Success" flow, checks that a real Paystack subscription was created (the
in-app Cancel becomes available once subscription.create arrives), then
cancels and checks the plan is kept until the end of the paid period.

Run by .github/workflows/staging-e2e.yml from the repo root (it lives outside
backend/ because backend/__init__.py imports the app). Never point this at production:
it refuses to run unless the API reports env=staging.
"""

import os
import re
import secrets
import time
from datetime import datetime

import pytest
from playwright.sync_api import APIRequestContext, Page, Playwright, expect
from playwright.sync_api import Error as PlaywrightError

WEB = os.environ.get("STAGING_WEB_URL", "https://lawmate-staging-web.onrender.com").rstrip("/")
API = os.environ.get("STAGING_API_URL", "https://lawmate-staging-api.onrender.com").rstrip("/")


@pytest.fixture(scope="module")
def api(playwright: Playwright) -> APIRequestContext:
    ctx = playwright.request.new_context(base_url=API, timeout=90_000)
    health = ctx.get("/health")
    assert health.ok, f"staging API not healthy: {health.status}"
    assert health.json().get("env") == "staging", "refusing to run billing e2e outside staging"
    yield ctx
    ctx.dispose()


def _poll(fn, timeout_s: float, every_s: float = 3.0):
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(every_s)
    return last


def _dump_checkout(page: Page) -> None:
    """Print what the page and the Paystack frames showed, so a CI failure says why."""
    print("Page text:", page.inner_text("body")[:1500])
    for frame in page.frames:
        print("Frame:", frame.url)
        if "paystack" in frame.url:
            try:
                print("  text:", frame.inner_text("body", timeout=5_000)[:1500])
            except PlaywrightError as exc:
                print("  unreadable:", exc)


def test_checkout_creates_subscription_then_cancel_keeps_access(page: Page, api: APIRequestContext):
    suffix = secrets.token_hex(4)
    email = f"e2e.billing+{suffix}@example.com"
    password = f"E2e-{secrets.token_urlsafe(9)}9A"
    reg = api.post(
        "/auth/register",
        data={"org_name": f"E2E Billing {suffix}", "full_name": "E2E Billing", "email": email, "password": password},
    )
    assert reg.ok, reg.text()
    token = reg.json()["tokens"]["access_token"]
    auth = {"Authorization": f"Bearer {token}"}

    # Print any failed API call from the browser, so a CI failure says why
    def log_failed_api(response):
        if API in response.url and response.status >= 400:
            try:
                body = response.text()[:500]
            except PlaywrightError:
                body = "<unreadable>"
            print(f"API {response.request.method} {response.url} -> {response.status}: {body}")

    page.on("response", log_failed_api)

    # Sign in through the UI
    page.set_default_timeout(60_000)
    page.goto(f"{WEB}/#/login")
    page.fill("#login-email", email)
    page.fill("#login-password", password)
    page.click('button[type="submit"]')
    expect(page).not_to_have_url(re.compile(r".*#/login$"))

    # Subscribe to Professional, monthly
    page.goto(f"{WEB}/#/admin/billing")
    expect(page.get_by_text("Compare Plans")).to_be_visible()
    pro_card = page.locator("div.relative").filter(has_text="For small practices").last
    pro_card.get_by_role("button", name="Subscribe").click()

    # Paystack test checkout: choose "Success" and pay
    checkout = page.frame_locator("iframe[src*='paystack']").first
    try:
        checkout.get_by_text("Success", exact=True).click()
    except PlaywrightError:
        _dump_checkout(page)
        raise
    checkout.get_by_role("button", name=re.compile(r"Pay NGN\s*15,000")).click()
    # A new firm is in its 30-day trial, so the plan is booked to start when
    # the trial ends rather than activated today (no trial days are lost).
    expect(page.get_by_text("Professional plan booked")).to_be_visible(timeout=90_000)
    expect(page.get_by_text("Free trial, then Professional")).to_be_visible()

    # The payment is recorded and Paystack created a subscription for it
    history = api.get("/billing/history", headers=auth).json()
    assert [(h["plan"], h["billing_interval"], h["amount_ngn"]) for h in history] == [("pro", "monthly", 15000)]

    def subscribed():
        sub = api.get("/billing/subscription", headers=auth).json()
        return sub if sub.get("can_cancel") else None

    sub = _poll(subscribed, timeout_s=180)
    assert sub, "no Paystack subscription stored: subscription.create never arrived or checkout was a one-off charge"
    assert (sub["plan"], sub["billing_interval"]) == ("pro", "monthly")
    assert sub["current_period_end"]
    # Still in the trial, and the payment covers one month from the trial's end
    assert sub["trial_active"] is True
    assert sub["effective_plan"] == "trial"
    trial_end = datetime.fromisoformat(sub["trial_ends_at"])
    period_end = datetime.fromisoformat(sub["current_period_end"])
    assert 28 <= (period_end - trial_end).days <= 31, (sub["trial_ends_at"], sub["current_period_end"])

    # Cancel in the app: the plan stays until the end of the paid month
    page.reload()
    page.get_by_role("button", name="Cancel Subscription").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Cancel Subscription").click()
    expect(page.get_by_text("Subscription cancelled")).to_be_visible()

    after = api.get("/billing/subscription", headers=auth).json()
    assert after["plan"] == "pro"
    assert after["plan_expiry_reason"] == "cancelled"
    assert after["plan_expires_at"]
    assert after["can_cancel"] is False
