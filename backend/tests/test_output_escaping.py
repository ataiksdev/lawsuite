"""
User-entered text must be HTML-escaped in every rendered document.

Invoices (rendered to PDF) and activity reports (downloadable as HTML) are
built with Jinja templates from client names, matter titles, notes and line
item descriptions. Without autoescaping, a client named
`<script>...</script>` would run script in the browser of anyone who opens
the report (stored XSS), and could inject markup into invoice PDFs.
"""

from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient

PAYLOAD = "<script>alert('x')</script>"
ESCAPED = "&lt;script&gt;"


async def _register(client: AsyncClient, email: str) -> dict:
    reg = await client.post(
        "/auth/register",
        json={
            "org_name": f"Firm {PAYLOAD}",
            "full_name": "Escape Tester",
            "email": email,
            "password": "TestPass123!",
        },
    )
    assert reg.status_code == 201, reg.text
    return {"Authorization": f"Bearer {reg.json()['tokens']['access_token']}"}


@pytest.mark.asyncio
async def test_report_html_escapes_user_text(client: AsyncClient):
    headers = await _register(client, "escape-report@test.ng")
    cl = await client.post("/clients/", json={"name": f"Client {PAYLOAD}"}, headers=headers)
    matter = await client.post(
        "/matters/",
        json={"title": f"Matter {PAYLOAD}", "matter_type": "advisory", "client_id": cl.json()["id"]},
        headers=headers,
    )
    await client.patch(f"/matters/{matter.json()['id']}/status", json={"status": "open"}, headers=headers)

    gen = await client.post(
        "/reports/generate", json={"period_type": "monthly", "export_to_drive": False}, headers=headers
    )
    assert gen.status_code == 201, gen.text
    report_id = gen.json()["report"]["id"]

    resp = await client.get(f"/reports/{report_id}/download?format=html", headers=headers)

    assert resp.status_code == 200
    assert PAYLOAD not in resp.text
    assert ESCAPED in resp.text


@pytest.mark.asyncio
async def test_invoice_pdf_html_escapes_user_text(client: AsyncClient):
    headers = await _register(client, "escape-invoice@test.ng")
    cl = await client.post("/clients/", json={"name": f"Client {PAYLOAD}"}, headers=headers)
    draft = await client.post(
        "/invoices",
        json={
            "client_id": cl.json()["id"],
            "notes": f"Notes {PAYLOAD}",
            "line_items": [
                {"kind": "professional_fee", "description": f"Fee {PAYLOAD}", "unit_amount_kobo": 1_000_000}
            ],
        },
        headers=headers,
    )
    assert draft.status_code == 201, draft.text

    rendered: list[str] = []

    def capture(html, dest, **kwargs):
        rendered.append(html)
        dest.write(b"%PDF-1.4 test")
        return MagicMock(err=0)

    with patch("app.services.invoice_service.pisa.CreatePDF", side_effect=capture):
        resp = await client.get(f"/invoices/{draft.json()['id']}/pdf", headers=headers)

    assert resp.status_code == 200
    assert rendered, "invoice HTML was not rendered"
    assert PAYLOAD not in rendered[0]
    assert ESCAPED in rendered[0]
