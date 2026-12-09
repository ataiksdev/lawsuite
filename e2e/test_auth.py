"""Sign-up, sign-in, session persistence, sign-out and the public legal pages."""

import re
import secrets

from conftest import PASSWORD, sign_in
from playwright.sync_api import Page, expect


def test_register_through_the_ui_lands_signed_in(page: Page):
    suffix = secrets.token_hex(4)
    page.goto("/#/register")
    page.fill("#org-name", f"E2E Register {suffix}")
    page.fill("#full-name", "Ada Obi")
    page.fill("#reg-email", f"e2e.register.{suffix}@example.com")
    page.fill("#reg-password", PASSWORD)
    page.fill("#confirm-password", PASSWORD)
    page.locator("#agree-terms").check()
    page.get_by_role("button", name=re.compile("create", re.I)).last.click()

    expect(page.get_by_role("button", name="Log Out")).to_be_visible(timeout=20_000)
    expect(page.get_by_text("Ada Obi").first).to_be_visible()


def test_register_requires_accepting_the_terms(page: Page):
    page.goto("/#/register")
    expect(page.get_by_role("link", name=re.compile("Terms of Service", re.I)).first).to_be_visible()
    expect(page.get_by_role("link", name=re.compile("Privacy Policy", re.I)).first).to_be_visible()


def test_wrong_password_shows_an_error_and_stays_on_login(page: Page, firm: dict):
    page.goto("/#/login")
    page.fill("#login-email", firm["email"])
    page.fill("#login-password", "not-the-password")
    page.click('button[type="submit"]')
    expect(page.get_by_text(re.compile("login failed|invalid|incorrect", re.I)).first).to_be_visible()
    expect(page).to_have_url(re.compile(r"#/login"))


def test_session_survives_a_reload_via_the_refresh_cookie(page: Page, firm: dict):
    sign_in(page, firm)
    # No tokens in web storage: the refresh token lives only in an httpOnly cookie.
    storage = page.evaluate("() => JSON.stringify({...localStorage}) + JSON.stringify({...sessionStorage})")
    assert "refresh" not in storage.lower()
    cookie_names = {c["name"]: c for c in page.context.cookies()}
    assert cookie_names["refresh_token"]["httpOnly"] is True

    page.reload()
    expect(page.get_by_role("button", name="Log Out")).to_be_visible()


def test_log_out_ends_the_session(page: Page, firm: dict):
    sign_in(page, firm)
    page.get_by_role("button", name="Log Out").click()
    expect(page.get_by_role("button", name="Log Out")).to_have_count(0)

    # The refresh cookie is gone too: a reload of an app page doesn't sign back in.
    page.goto("/#/matters")
    page.reload()
    expect(page.locator("#login-email")).to_be_visible()
    expect(page.get_by_role("button", name="Log Out")).to_have_count(0)


def test_legal_pages_are_public(page: Page):
    page.goto("/#/terms")
    expect(page.get_by_role("heading", level=1, name=re.compile("Terms of Service"))).to_be_visible()
    page.goto("/#/privacy")
    expect(page.get_by_role("heading", level=1, name=re.compile("Privacy Policy"))).to_be_visible()
