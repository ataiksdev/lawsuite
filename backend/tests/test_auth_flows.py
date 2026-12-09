"""Auth flows not covered elsewhere: password reset, org switching, backup codes, Google login."""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pyotp
from httpx import AsyncClient
from sqlalchemy import select

from app.models.user import OrganisationMember, User, UserRole
from tests.helpers import PASSWORD, register_firm

NEW_PASSWORD = "NewPass456!"


async def _user(db_session, email: str) -> User:
    db_session.expire_all()
    return (await db_session.execute(select(User).where(User.email == email))).scalar_one()


async def _request_reset(client: AsyncClient, email: str) -> str:
    """Ask for a reset email and return the raw token from the emailed link."""
    with patch("app.services.email_service.send_password_reset_email", new=AsyncMock()) as send:
        resp = await client.post("/auth/forgot-password", json={"email": email})
    assert resp.status_code == 200
    send.assert_awaited_once()
    return send.await_args.kwargs["reset_url"].split("token=")[1]


# ─── Forgot / reset password ─────────────────────────────────────────────────


async def test_forgot_password_does_not_reveal_unknown_emails(client: AsyncClient):
    with patch("app.services.email_service.send_password_reset_email", new=AsyncMock()) as send:
        resp = await client.post("/auth/forgot-password", json={"email": "nobody@example.ng"})
    assert resp.status_code == 200
    send.assert_not_called()


async def test_password_reset_end_to_end(client: AsyncClient, db_session):
    firm = await register_firm(client)
    with patch("app.services.email_service.send_password_reset_email", new=AsyncMock()) as send:
        resp = await client.post("/auth/forgot-password", json={"email": firm["email"]})
    assert resp.status_code == 200
    send.assert_awaited_once()
    # The response must never carry the reset link itself.
    assert "token" not in resp.text

    token = await _request_reset(client, firm["email"])
    # Only a hash of the token is stored, so a database leak gives no working link.
    from app.core.security import hash_token

    stored = (await _user(db_session, firm["email"])).password_reset_token
    assert stored == hash_token(token) != token

    reset = await client.post("/auth/reset-password", json={"token": token, "password": NEW_PASSWORD})
    assert reset.status_code == 204

    old = await client.post("/auth/login", json={"email": firm["email"], "password": PASSWORD})
    assert old.status_code == 401
    new = await client.post("/auth/login", json={"email": firm["email"], "password": NEW_PASSWORD})
    assert new.status_code == 200

    # Single use: the same token can't be replayed.
    again = await client.post("/auth/reset-password", json={"token": token, "password": "Another789!"})
    assert again.status_code == 404


async def test_password_reset_revokes_existing_sessions(client: AsyncClient, db_session):
    firm = await register_firm(client)
    token = await _request_reset(client, firm["email"])
    await client.post("/auth/reset-password", json={"token": token, "password": NEW_PASSWORD})

    # Both the access token and the refresh cookie from before the reset stop working.
    assert (await client.get("/auth/me", headers=firm["headers"])).status_code == 401
    assert (await client.post("/auth/refresh")).status_code == 401


async def test_password_reset_rejects_expired_and_bad_tokens(client: AsyncClient, db_session):
    firm = await register_firm(client)
    token = await _request_reset(client, firm["email"])
    user = await _user(db_session, firm["email"])
    user.password_reset_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.commit()

    expired = await client.post("/auth/reset-password", json={"token": token, "password": NEW_PASSWORD})
    assert expired.status_code == 410
    bad = await client.post("/auth/reset-password", json={"token": "made-up", "password": NEW_PASSWORD})
    assert bad.status_code == 404
    weak = await client.post("/auth/reset-password", json={"token": "made-up", "password": "short"})
    assert weak.status_code == 422


# ─── Multiple organisations ──────────────────────────────────────────────────


async def test_my_orgs_and_switch_org(client: AsyncClient, db_session):
    home = await register_firm(client, "home")
    second = await register_firm(client, "second")
    user = await _user(db_session, home["email"])
    db_session.add(
        OrganisationMember(organisation_id=uuid.UUID(second["org_id"]), user_id=user.id, role=UserRole.member)
    )
    await db_session.commit()

    orgs = await client.get("/auth/my-orgs", headers=home["headers"])
    assert orgs.status_code == 200
    by_id = {o["id"]: o for o in orgs.json()}
    assert by_id[home["org_id"]]["is_current"] is True
    assert by_id[second["org_id"]]["role"] == "member"

    switched = await client.post("/auth/switch-org", json={"org_id": second["org_id"]}, headers=home["headers"])
    assert switched.status_code == 200
    new_headers = {"Authorization": f"Bearer {switched.json()['access_token']}"}
    me = await client.get("/auth/organisation", headers=new_headers)
    assert me.json()["id"] == second["org_id"]
    # The switched token carries the member role from that org, not admin.
    assert (await client.post("/auth/invite", json={"email": "x@example.ng"}, headers=new_headers)).status_code == 403


async def test_switch_org_refuses_orgs_you_dont_belong_to(client: AsyncClient):
    mine = await register_firm(client, "mine")
    theirs = await register_firm(client, "theirs")
    resp = await client.post("/auth/switch-org", json={"org_id": theirs["org_id"]}, headers=mine["headers"])
    assert resp.status_code == 403


# ─── MFA backup codes ────────────────────────────────────────────────────────


async def test_regenerate_backup_codes_needs_a_valid_code(client: AsyncClient):
    firm = await register_firm(client)
    headers = firm["headers"]
    secret = (await client.post("/auth/mfa/setup", headers=headers)).json()["secret"]
    first = await client.post("/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers=headers)
    old_codes = first.json()["backup_codes"]

    bad = await client.post("/auth/mfa/backup-codes/regenerate", json={"code": "000000"}, headers=headers)
    assert bad.status_code in (400, 401)

    good = await client.post(
        "/auth/mfa/backup-codes/regenerate", json={"code": pyotp.TOTP(secret).now()}, headers=headers
    )
    assert good.status_code == 200
    new_codes = good.json()["backup_codes"]
    assert len(new_codes) == 8
    assert set(new_codes).isdisjoint(old_codes)


# ─── Google sign-in ──────────────────────────────────────────────────────────


async def test_google_login_redirects_to_google_with_state(client: AsyncClient):
    from app.core.config import settings

    with (
        patch.object(settings, "google_client_id", "test-client-id"),
        patch.object(settings, "google_client_secret", "test-secret"),
        patch.object(settings, "google_signin_redirect_uri", "https://app.test/api/auth/google/callback"),
    ):
        resp = await client.get("/auth/google/login", follow_redirects=False)
    assert resp.status_code in (302, 307, 200)
    location = resp.headers["location"]
    assert "accounts.google.com" in location
    state = resp.cookies.get("google_oauth_state")
    assert state and f"state={state}" in location
    set_cookie = resp.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "secure" in set_cookie


async def test_google_login_is_unavailable_until_configured(client: AsyncClient):
    from app.core.config import settings

    with patch.object(settings, "google_client_id", ""):
        resp = await client.get("/auth/google/login", follow_redirects=False)
    assert resp.status_code == 503
    assert "google_oauth_state" not in resp.cookies


async def test_stored_reset_hash_is_not_itself_a_working_token(client: AsyncClient, db_session):
    firm = await register_firm(client)
    await _request_reset(client, firm["email"])
    stored = (await _user(db_session, firm["email"])).password_reset_token
    resp = await client.post("/auth/reset-password", json={"token": stored, "password": NEW_PASSWORD})
    assert resp.status_code == 404


async def test_invite_tokens_are_stored_hashed(client: AsyncClient, db_session):
    from app.core.security import hash_token

    firm = await register_firm(client)
    invite = await client.post(
        "/auth/invite", json={"email": "new.member@example.ng", "full_name": "New Member"}, headers=firm["headers"]
    )
    assert invite.status_code == 201, invite.text
    token = invite.json()["invite_url"].split("token=")[1]
    stored = (await _user(db_session, "new.member@example.ng")).invite_token
    assert stored == hash_token(token) != token
    assert (await client.get(f"/auth/invite-check?token={token}")).status_code == 200
    assert (await client.get(f"/auth/invite-check?token={stored}")).status_code == 404
