"""
Browser end-to-end tests for Lawmate.

They run against a production build of the frontend whose /api proxy points
at a real backend and database (see .github/workflows/e2e.yml), so they test
what users get: the same-origin proxy, the httpOnly refresh cookie, routing,
and the API together. Every test seeds its own firm through the API, so the
suite needs no demo data and can run against any empty environment.

Never point E2E_WEB_URL at production: tests create firms and data.
"""

import json
import os
import re
import secrets
import urllib.request

import pytest
from playwright.sync_api import Page, expect

WEB = os.environ.get("E2E_WEB_URL", "http://localhost:3000").rstrip("/")
PASSWORD = "E2ePass123!x"


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    # Lets a machine with a preinstalled Chromium (not Playwright's download) run the suite.
    path = os.environ.get("E2E_CHROMIUM_PATH")
    if path:
        return {**browser_type_launch_args, "executable_path": path, "args": ["--no-sandbox"]}
    return browser_type_launch_args


@pytest.fixture(scope="session")
def base_url() -> str:
    return WEB


def api(method: str, path: str, body: dict | None = None, token: str | None = None) -> dict:
    """Call the backend through the frontend's /api proxy, as the browser does."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        f"{WEB}/api{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
        method=method,
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def new_firm(label: str = "") -> dict:
    suffix = secrets.token_hex(4)
    email = f"e2e.{label or 'user'}.{suffix}@example.com"
    body = api(
        "POST",
        "/auth/register",
        {"org_name": f"E2E {label or 'Firm'} {suffix}", "full_name": "Ada Obi", "email": email, "password": PASSWORD},
    )
    return {"email": email, "password": PASSWORD, "token": body["tokens"]["access_token"], "org": body["organisation"]}


@pytest.fixture
def firm() -> dict:
    return new_firm()


def sign_in(page: Page, firm: dict) -> None:
    page.goto("/#/login")
    page.fill("#login-email", firm["email"])
    page.fill("#login-password", firm["password"])
    page.click('button[type="submit"]')
    expect(page).not_to_have_url(re.compile(r"#/login"))
    expect(page.get_by_role("button", name="Log Out")).to_be_visible()


@pytest.fixture
def signed_in(page: Page, firm: dict) -> dict:
    page.set_default_timeout(20_000)
    sign_in(page, firm)
    return firm


def pick(page: Page, trigger, option: str) -> None:
    """Choose an option in a Radix select."""
    trigger.click()
    page.get_by_role("option", name=option, exact=True).click()
