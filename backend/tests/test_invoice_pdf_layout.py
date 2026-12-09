# backend/tests/test_invoice_pdf_layout.py
"""The invoice PDF's content: what the redesigned template prints."""

from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient

from app.services.invoice_service import _accent_palette, _monogram

REGISTER = {
    "email": "pdf-layout@test.ng",
    "password": "SecurePass123!",
    "full_name": "Ada Obi",
    "org_name": "Aesir Attorneys",
}


async def _render_html(client: AsyncClient, headers: dict, invoice_id: str) -> str:
    rendered: list[str] = []

    def capture(html, dest):
        rendered.append(html)
        dest.write(b"%PDF-1.4 test")
        return MagicMock(err=0)

    with patch("app.services.invoice_service.pisa.CreatePDF", side_effect=capture):
        resp = await client.get(f"/invoices/{invoice_id}/pdf", headers=headers)
    assert resp.status_code == 200, resp.text
    return rendered[0]


async def _setup(client: AsyncClient) -> tuple[dict, str]:
    resp = await client.post("/auth/register", json=REGISTER)
    assert resp.status_code == 201, resp.text
    headers = {"Authorization": f"Bearer {resp.json()['tokens']['access_token']}"}
    cl = await client.post(
        "/clients/",
        json={
            "name": "Acne Expert Skin Ltd",
            "email": "accounts@acne.ng",
            "billing_address": "12 Admiralty Way, Lekki",
        },
        headers=headers,
    )
    assert cl.status_code == 201, cl.text
    draft = await client.post(
        "/invoices",
        json={
            "client_id": cl.json()["id"],
            "line_items": [
                {"kind": "professional_fee", "description": "Drafting of contract", "unit_amount_kobo": 5_000_000}
            ],
        },
        headers=headers,
    )
    assert draft.status_code == 201, draft.text
    return headers, draft.json()["id"]


@pytest.mark.asyncio
async def test_draft_invoice_pdf_layout(client: AsyncClient):
    headers, invoice_id = await _setup(client)
    html = await _render_html(client, headers, invoice_id)

    assert html.count(">DRAFT<") == 1  # one status badge, not two
    assert "Not yet issued" in html
    assert "VAT (7.5%)" in html
    assert "accounts@acne.ng" in html and "12 Admiralty Way, Lekki" in html
    assert ">AA<" in html  # monogram when there is no logo
    assert "How to pay" not in html  # no bank details set yet
    assert "Page <pdf:pagenumber" in html


@pytest.mark.asyncio
async def test_issued_invoice_pdf_shows_number_and_bank_details(client: AsyncClient):
    headers, invoice_id = await _setup(client)
    org = await client.patch(
        "/auth/organisation",
        json={
            "bank_name": "Zenith Bank",
            "bank_account_number": "1012345678",
            "invoice_terms": "Payment due within 14 days.",
            "brand_color": "#7a1f2b",
        },
        headers=headers,
    )
    assert org.status_code == 200, org.text
    issued = await client.post(f"/invoices/{invoice_id}/issue", headers=headers)
    assert issued.status_code == 200, issued.text
    number = issued.json()["number"]

    html = await _render_html(client, headers, invoice_id)
    assert number in html
    assert "How to pay" in html
    assert "Zenith Bank" in html and "1012345678" in html
    assert "Aesir Attorneys" in html  # account name falls back to the firm name
    assert "Payment due within 14 days." in html
    assert "#7a1f2b" in html
    assert ">ISSUED<" in html


def test_accent_palette_defaults_and_darkens_light_colours():
    assert _accent_palette(None)["base"] == "#1f3a5f"
    assert _accent_palette("not-a-colour")["base"] == "#1f3a5f"
    assert _accent_palette("#7a1f2b")["base"] == "#7a1f2b"
    # A pale yellow would make white header text unreadable, so it is darkened.
    assert _accent_palette("#ffee88")["base"] != "#ffee88"


def test_monogram():
    assert _monogram("Aesir Attorneys") == "AA"
    assert _monogram("Bello & Partners LLP") == "BP"
    assert _monogram("Chambers") == "C"
