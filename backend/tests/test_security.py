"""Security regression tests: token handling, tenant isolation, rate limits, cookies, CORS.

These are the checks an attacker would try first against a multi-firm
practice management app. Each one should fail closed.
"""

import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.core.rate_limit import limiter
from app.core.security import create_refresh_token
from tests.helpers import PASSWORD, create_client_and_matter, register_firm


def _forge(claims: dict, secret: str | None = None, alg: str = "HS256") -> str:
    base = {"type": "access", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}
    return jwt.encode({**base, **claims}, secret or settings.jwt_secret, algorithm=alg)


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ─── Tokens ──────────────────────────────────────────────────────────────────


async def test_token_signed_with_another_secret_is_rejected(client: AsyncClient):
    firm = await register_firm(client)
    token = _forge({"sub": firm["user_id"], "org_id": firm["org_id"], "role": "admin"}, secret="attacker-secret")
    assert (await client.get("/auth/me", headers=_bearer(token))).status_code == 401


async def test_unsigned_alg_none_token_is_rejected(client: AsyncClient):
    firm = await register_firm(client)

    def b64(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    exp = int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp())
    payload = {"sub": firm["user_id"], "org_id": firm["org_id"], "role": "admin", "type": "access", "exp": exp}
    token = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(payload)}."
    assert (await client.get("/auth/me", headers=_bearer(token))).status_code == 401


async def test_tampered_payload_breaks_the_signature(client: AsyncClient):
    """Changing org_id in a genuine token (to read another firm) must fail."""
    mine = await register_firm(client, "mine")
    theirs = await register_firm(client, "theirs")
    header, payload, signature = mine["token"].split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    claims["org_id"] = theirs["org_id"]
    forged_payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    token = f"{header}.{forged_payload}.{signature}"
    assert (await client.get("/clients/", headers=_bearer(token))).status_code == 401


async def test_expired_token_is_rejected(client: AsyncClient):
    firm = await register_firm(client)
    token = _forge(
        {
            "sub": firm["user_id"],
            "org_id": firm["org_id"],
            "role": "admin",
            "exp": datetime.now(timezone.utc) - timedelta(seconds=1),
        }
    )
    assert (await client.get("/auth/me", headers=_bearer(token))).status_code == 401


async def test_refresh_token_cannot_be_used_as_access_token(client: AsyncClient):
    firm = await register_firm(client)
    refresh = create_refresh_token(firm["user_id"], firm["org_id"])
    assert (await client.get("/auth/me", headers=_bearer(refresh))).status_code == 401


async def test_token_without_org_claim_is_rejected(client: AsyncClient):
    firm = await register_firm(client)
    token = _forge({"sub": firm["user_id"], "role": "admin"})
    assert (await client.get("/clients/", headers=_bearer(token))).status_code == 401


async def test_garbage_and_missing_tokens_are_rejected(client: AsyncClient):
    assert (await client.get("/auth/me")).status_code == 401
    assert (await client.get("/auth/me", headers=_bearer("not.a.jwt"))).status_code == 401
    assert (await client.get("/auth/me", headers={"Authorization": "Basic abc"})).status_code in (401, 403)


# ─── Tenant isolation (IDOR) ─────────────────────────────────────────────────


@pytest.fixture
async def two_firms(client: AsyncClient) -> dict:
    """Firm A with a client, matter, task, invoice and disbursement; firm B empty."""
    a = await register_firm(client, "firm-a")
    b = await register_firm(client, "firm-b")
    client_id, matter_id = await create_client_and_matter(client, a["headers"], title="Secret Matter")
    task = await client.post(f"/matters/{matter_id}/tasks", json={"title": "Secret task"}, headers=a["headers"])
    invoice = await client.post(
        "/invoices",
        json={
            "client_id": client_id,
            "line_items": [
                {"kind": "professional_fee", "description": "Fee", "unit_amount_kobo": 100_000, "matter_id": matter_id}
            ],
        },
        headers=a["headers"],
    )
    disbursement = await client.post(
        f"/matters/{matter_id}/disbursements",
        json={"description": "Filing fee", "amount_kobo": 50_000, "incurred_on": str(datetime.now().date())},
        headers=a["headers"],
    )
    return {
        "a": a,
        "b": b,
        "client_id": client_id,
        "matter_id": matter_id,
        "task_id": task.json()["id"],
        "invoice_id": invoice.json()["id"],
        "disbursement_id": disbursement.json().get("id"),
    }


READ_PATHS = [
    "/clients/{client_id}",
    "/matters/{matter_id}",
    "/matters/{matter_id}/activity",
    "/matters/{matter_id}/tasks",
    "/matters/{matter_id}/tasks/{task_id}/comments",
    "/matters/{matter_id}/documents",
    "/matters/{matter_id}/fee-arrangements",
    "/matters/{matter_id}/disbursements",
    "/calendar/events",
    "/invoices/{invoice_id}",
    "/invoices/{invoice_id}/pdf",
]


@pytest.mark.parametrize("template", READ_PATHS)
async def test_other_firm_cannot_read(client: AsyncClient, two_firms: dict, template: str):
    path = template.format(**two_firms)
    own = await client.get(path, headers=two_firms["a"]["headers"])
    assert own.status_code == 200, f"{path} should work for its owner: {own.text}"

    foreign = await client.get(path, headers=two_firms["b"]["headers"])
    assert foreign.status_code in (403, 404) or foreign.json() in (
        [],
        {"items": [], "total": 0},
    ), f"{path} leaked to another firm: {foreign.status_code} {foreign.text[:200]}"
    assert "Secret" not in foreign.text


WRITE_CALLS = [
    ("patch", "/clients/{client_id}", {"name": "Hijacked"}),
    ("patch", "/matters/{matter_id}", {"title": "Hijacked"}),
    ("patch", "/matters/{matter_id}/status", {"status": "closed"}),
    ("patch", "/matters/{matter_id}/tasks/{task_id}", {"title": "Hijacked"}),
    ("post", "/matters/{matter_id}/tasks", {"title": "Planted task"}),
    (
        "post",
        "/matters/{matter_id}/disbursements",
        {"description": "Planted", "amount_kobo": 1, "incurred_on": "2026-01-01"},
    ),
    ("patch", "/invoices/{invoice_id}", {"notes": "Hijacked"}),
    ("post", "/invoices/{invoice_id}/issue", None),
    ("delete", "/matters/{matter_id}/tasks/{task_id}", None),
    ("delete", "/invoices/{invoice_id}", None),
    ("delete", "/matters/{matter_id}", None),
    ("delete", "/clients/{client_id}", None),
]


@pytest.mark.parametrize("method,template,body", WRITE_CALLS)
async def test_other_firm_cannot_write(client: AsyncClient, two_firms: dict, method: str, template: str, body):
    path = template.format(**two_firms)
    kwargs = {"headers": two_firms["b"]["headers"]}
    if body is not None:
        kwargs["json"] = body
    resp = await getattr(client, method)(path, **kwargs)
    assert resp.status_code in (403, 404, 422), f"{method.upper()} {path} -> {resp.status_code} {resp.text[:200]}"

    # Firm A's data is untouched.
    a = two_firms["a"]["headers"]
    matter = await client.get(f"/matters/{two_firms['matter_id']}", headers=a)
    assert matter.status_code == 200 and matter.json()["title"] == "Secret Matter"
    assert matter.json()["status"] != "closed"
    tasks = await client.get(f"/matters/{two_firms['matter_id']}/tasks", headers=a)
    titles = [t["title"] for t in tasks.json()["items"]]
    assert titles == ["Secret task"]
    invoice = await client.get(f"/invoices/{two_firms['invoice_id']}", headers=a)
    assert invoice.status_code == 200 and invoice.json()["status"] == "draft"
    cl = await client.get(f"/clients/{two_firms['client_id']}", headers=a)
    assert cl.status_code == 200 and cl.json()["name"] != "Hijacked"


async def test_cannot_attach_another_firms_client_to_a_matter(client: AsyncClient, two_firms: dict):
    resp = await client.post(
        "/matters/",
        json={"title": "Sneaky", "matter_type": "advisory", "client_id": two_firms["client_id"]},
        headers=two_firms["b"]["headers"],
    )
    assert resp.status_code in (400, 403, 404, 422)


async def test_cannot_invoice_another_firms_client(client: AsyncClient, two_firms: dict):
    resp = await client.post("/invoices", json={"client_id": two_firms["client_id"]}, headers=two_firms["b"]["headers"])
    assert resp.status_code in (400, 403, 404, 422)


async def test_random_ids_return_404_not_500(client: AsyncClient):
    firm = await register_firm(client)
    for path in [f"/matters/{uuid.uuid4()}", f"/clients/{uuid.uuid4()}", f"/invoices/{uuid.uuid4()}"]:
        assert (await client.get(path, headers=firm["headers"])).status_code == 404


# ─── Rate limits ─────────────────────────────────────────────────────────────


@pytest.fixture
def rate_limited(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    yield
    limiter.reset()


async def test_login_is_rate_limited(client: AsyncClient, rate_limited):
    statuses = []
    for _ in range(7):
        resp = await client.post("/auth/login", json={"email": "victim@example.ng", "password": "guess"})
        statuses.append(resp.status_code)
    assert 429 in statuses
    assert statuses.index(429) <= 5


async def test_forgot_password_is_rate_limited(client: AsyncClient, rate_limited):
    statuses = [
        (await client.post("/auth/forgot-password", json={"email": "victim@example.ng"})).status_code for _ in range(5)
    ]
    assert 429 in statuses


# ─── Cookies and CORS ────────────────────────────────────────────────────────


async def test_refresh_cookie_is_httponly_secure_and_not_in_body(client: AsyncClient):
    firm = await register_firm(client)
    # A browser always sends Origin on a POST; only native clients without one
    # (the desktop app's sync) get the token in the body — see test_auth.py.
    login = await client.post(
        "/auth/login",
        json={"email": firm["email"], "password": PASSWORD},
        headers={"Origin": "https://lawmate.com.ng"},
    )
    cookie = login.headers["set-cookie"].lower()
    assert "refresh_token=" in cookie
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=lax" in cookie
    assert "refresh_token" not in login.json().get("tokens", login.json())


async def test_cors_refuses_unknown_origins(client: AsyncClient):
    resp = await client.options(
        "/auth/login",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert resp.headers.get("access-control-allow-origin") != "https://evil.example"


async def test_api_docs_are_not_public_outside_development(client: AsyncClient):
    assert (await client.get("/openapi.json")).status_code == 404
    assert (await client.get("/docs")).status_code == 404


# ─── Immediate revocation ────────────────────────────────────────────────────


async def _add_member(client: AsyncClient, db_session, firm: dict, role: str = "member") -> dict:
    """A second, real member of `firm`, signed in with their own token."""
    from app.core.security import create_access_token
    from app.models.user import OrganisationMember, User, UserRole

    user = User(email=f"m-{uuid.uuid4().hex[:6]}@example.ng", full_name="Second Lawyer", is_active=True)
    db_session.add(user)
    await db_session.flush()
    db_session.add(OrganisationMember(organisation_id=uuid.UUID(firm["org_id"]), user_id=user.id, role=UserRole(role)))
    await db_session.commit()
    token = create_access_token(str(user.id), firm["org_id"], role, user.token_version)
    return {"user_id": str(user.id), "headers": _bearer(token)}


async def test_removed_member_loses_access_at_once(client: AsyncClient, db_session):
    firm = await register_firm(client)
    member = await _add_member(client, db_session, firm)
    assert (await client.get("/clients/", headers=member["headers"])).status_code == 200

    removed = await client.delete(f"/auth/members/{member['user_id']}", headers=firm["headers"])
    assert removed.status_code == 204
    assert (await client.get("/clients/", headers=member["headers"])).status_code == 401


async def test_password_change_revokes_existing_access_tokens(client: AsyncClient):
    firm = await register_firm(client)
    old_headers = firm["headers"]
    changed = await client.post(
        "/auth/me/change-password",
        json={"current_password": PASSWORD, "new_password": "NewPass456!"},
        headers=old_headers,
    )
    assert changed.status_code == 200
    assert (await client.get("/auth/me", headers=old_headers)).status_code == 401
    fresh = _bearer(changed.json()["access_token"])
    assert (await client.get("/auth/me", headers=fresh)).status_code == 200


async def test_logout_everywhere_revokes_access_tokens(client: AsyncClient):
    firm = await register_firm(client)
    resp = await client.post("/auth/logout-everywhere", headers=firm["headers"])
    assert resp.status_code == 200
    assert (await client.get("/auth/me", headers=firm["headers"])).status_code == 401
    assert (await client.get("/auth/me", headers=_bearer(resp.json()["access_token"]))).status_code == 200


async def test_demotion_applies_without_signing_in_again(client: AsyncClient, db_session):
    firm = await register_firm(client)
    member = await _add_member(client, db_session, firm)
    demoted = await client.patch(
        f"/auth/members/{member['user_id']}/role", json={"role": "viewer"}, headers=firm["headers"]
    )
    assert demoted.status_code == 200
    resp = await client.post("/clients/", json={"name": "Should not be created"}, headers=member["headers"])
    assert resp.status_code == 403


async def test_deactivated_user_is_cut_off(client: AsyncClient, db_session):
    from sqlalchemy import update

    from app.models.user import User

    firm = await register_firm(client)
    await db_session.execute(update(User).where(User.id == uuid.UUID(firm["user_id"])).values(is_active=False))
    await db_session.commit()
    assert (await client.get("/auth/me", headers=firm["headers"])).status_code == 401


# ─── Per-account limits (not bypassable by spoofing X-Forwarded-For) ─────────


async def test_spoofed_ip_header_cannot_bypass_the_account_login_limit(client: AsyncClient, rate_limited):
    firm = await register_firm(client)
    statuses = []
    for i in range(12):
        resp = await client.post(
            "/auth/login",
            json={"email": firm["email"], "password": f"guess-{i}"},
            headers={"X-Forwarded-For": f"203.0.113.{i}"},  # a "new IP" every time
        )
        statuses.append(resp.status_code)
    assert statuses[:10] == [401] * 10
    assert statuses[10:] == [429, 429]

    # Even the right password is refused while the account is locked...
    right = await client.post(
        "/auth/login", json={"email": firm["email"], "password": PASSWORD}, headers={"X-Forwarded-For": "198.51.100.9"}
    )
    assert right.status_code == 429
    # ...but other accounts are unaffected.
    other = await register_firm(client, "other")
    ok = await client.post(
        "/auth/login",
        json={"email": other["email"], "password": PASSWORD},
        headers={"X-Forwarded-For": "198.51.100.10"},
    )
    assert ok.status_code == 200


async def test_successful_logins_do_not_count_towards_the_account_limit(client: AsyncClient, rate_limited):
    firm = await register_firm(client)
    for i in range(12):
        resp = await client.post(
            "/auth/login",
            json={"email": firm["email"], "password": PASSWORD},
            headers={"X-Forwarded-For": f"203.0.113.{i}"},
        )
        assert resp.status_code == 200


async def test_mfa_code_guessing_is_limited_per_account(client: AsyncClient, rate_limited):
    import pyotp

    firm = await register_firm(client)
    secret = (await client.post("/auth/mfa/setup", headers=firm["headers"])).json()["secret"]
    await client.post("/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers=firm["headers"])
    login = await client.post("/auth/login", json={"email": firm["email"], "password": PASSWORD})
    mfa_token = login.json()["mfa_token"]

    statuses = []
    for i in range(7):
        resp = await client.post(
            "/auth/mfa/validate",
            json={"mfa_token": mfa_token, "code": f"{i:06d}"},
            headers={"X-Forwarded-For": f"203.0.113.{i}"},
        )
        statuses.append(resp.status_code)
    assert 429 in statuses
    assert statuses.index(429) == 5


async def test_reset_emails_are_capped_per_account_without_revealing_it(client: AsyncClient, rate_limited):
    from unittest.mock import AsyncMock, patch

    firm = await register_firm(client)
    with patch("app.services.email_service.send_password_reset_email", new=AsyncMock()) as send:
        for i in range(5):
            resp = await client.post(
                "/auth/forgot-password", json={"email": firm["email"]}, headers={"X-Forwarded-For": f"203.0.113.{i}"}
            )
            assert resp.status_code == 200
    assert send.await_count == 3
