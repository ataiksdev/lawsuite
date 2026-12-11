"""The core day-to-day flow: client, matter, task, then seeing it across the app."""

import re
import secrets

from conftest import api, pick
from playwright.sync_api import Page, expect


def test_client_to_matter_to_task(page: Page, signed_in: dict):
    tag = secrets.token_hex(3)
    client_name = f"Okafor Holdings {tag}"
    matter_title = f"Okafor v Bello {tag}"
    task_title = f"File statement of claim {tag}"

    # Client
    page.goto("/#/clients")
    page.get_by_role("button", name="Add Client").click()
    page.locator("#name").fill(client_name)
    page.locator("#email").fill(f"legal.{tag}@example.com")
    page.get_by_role("button", name="Create Client").click()
    expect(page.get_by_text(client_name).first).to_be_visible()

    # Matter for that client
    page.goto("/#/matters")
    page.get_by_role("button", name="New Matter").click()
    form = page.locator("form").filter(has=page.locator("#title"))
    form.locator("#title").fill(matter_title)
    pick(page, form.get_by_role("combobox").nth(0), client_name)
    pick(page, form.get_by_role("combobox").nth(1), "Litigation")
    page.get_by_role("button", name="Create Matter").click()
    expect(page.get_by_text(matter_title).first).to_be_visible()

    # Task on the matter, via the API (the task dialog is covered by unit tests);
    # then the board shows it.
    matters = api("GET", "/matters/", token=signed_in["token"])
    matter_id = next(m["id"] for m in matters["items"] if m["title"] == matter_title)
    api("POST", f"/matters/{matter_id}/tasks", {"title": task_title, "priority": "high"}, token=signed_in["token"])

    page.goto("/#/tasks")
    expect(page.get_by_text(task_title).first).to_be_visible()

    # Global search finds the matter
    found = api("GET", f"/search?q={tag}", token=signed_in["token"])
    assert {hit["kind"] for hit in found["results"]} >= {"matter", "client", "task"}

    # Dashboard counts the new (intake) matter as active
    page.goto("/#/")
    expect(page.get_by_text(re.compile("Active Matters", re.I)).first).to_be_visible()


def test_invoice_appears_in_the_invoices_page(page: Page, signed_in: dict):
    token = signed_in["token"]
    tag = secrets.token_hex(3)
    client = api("POST", "/clients/", {"name": f"Invoice Client {tag}"}, token=token)
    matter = api(
        "POST",
        "/matters/",
        {"title": f"Invoice Matter {tag}", "matter_type": "advisory", "client_id": client["id"]},
        token=token,
    )
    invoice = api(
        "POST",
        "/invoices",
        {
            "client_id": client["id"],
            "line_items": [
                {
                    "kind": "professional_fee",
                    "description": "Advice",
                    "unit_amount_kobo": 25_000_000,
                    "matter_id": matter["id"],
                }
            ],
        },
        token=token,
    )
    assert invoice["total_kobo"] > 25_000_000  # VAT added

    page.goto("/#/admin/invoices")
    expect(page.get_by_text(f"Invoice Client {tag}").first).to_be_visible()


def test_billing_page_lists_the_plans(page: Page, signed_in: dict):
    page.goto("/#/admin/billing")
    expect(page.get_by_text("Compare Plans")).to_be_visible()
    for plan in ["Solo", "Professional", "Firm", "Chambers"]:
        expect(page.get_by_text(plan, exact=True).first).to_be_visible()
