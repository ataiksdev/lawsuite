"""One firm's records never show up for another firm, in the browser."""

import secrets

from conftest import api, new_firm, sign_in
from playwright.sync_api import Page, expect


def test_another_firms_matter_is_not_visible(page: Page):
    owner = new_firm("owner")
    tag = secrets.token_hex(3)
    client = api("POST", "/clients/", {"name": f"Private Client {tag}"}, token=owner["token"])
    matter = api(
        "POST",
        "/matters/",
        {"title": f"Private Matter {tag}", "matter_type": "advisory", "client_id": client["id"]},
        token=owner["token"],
    )

    intruder = new_firm("intruder")
    page.set_default_timeout(20_000)
    sign_in(page, intruder)

    page.goto("/#/matters")
    expect(page.get_by_text("No matters found").first).to_be_visible()
    expect(page.get_by_text(f"Private Matter {tag}")).to_have_count(0)

    page.goto(f"/#/matters/{matter['id']}")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text(f"Private Matter {tag}")).to_have_count(0)

    page.goto("/#/clients")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text(f"Private Client {tag}")).to_have_count(0)
