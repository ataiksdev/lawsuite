# backend/app/api/auth.py
import uuid

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import DB, AdminUser, AuthUser
from app.core.rate_limit import (
    ACCOUNT_LOGIN_FAILURES,
    ACCOUNT_MFA_FAILURES,
    ACCOUNT_RESET_REQUESTS,
    account_is_locked,
    limiter,
    raise_if_account_locked,
    record_account_attempt,
)
from app.core.security import clear_refresh_cookie, is_native_client
from app.core.upload_validation import validate_upload
from app.schemas.auth import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    InviteRequest,
    LoginRequest,
    MemberResponse,
    NotificationPreferences,
    OrgResponse,
    RegisterRequest,
    RegisterResponse,
    ResetPasswordRequest,
    TokenResponse,
    UpdateMemberRoleRequest,
    UpdateNotificationPreferencesRequest,
    UpdateOrgRequest,
    UpdateProfileRequest,
    UserResponse,
)
from app.services.auth_service import AuthService
from app.services.local_storage_service import LocalStorageService
from app.services.supabase_storage_service import SupabaseStorageService

router = APIRouter()


# ─── Registration ─────────────────────────────────────────────────────────────


@router.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, response: Response, db: DB):
    """Create a new organisation and admin user. Returns tokens immediately."""
    service = AuthService(db)
    user, org, tokens = await service.register(payload, response)
    return RegisterResponse(
        user=UserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role="admin",
            is_active=user.is_active,
            is_verified=user.is_verified,
            created_at=user.created_at,
        ),
        organisation=OrgResponse.model_validate(org),
        tokens=tokens,
    )


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
@limiter.limit("3/minute")
async def forgot_password(request: Request, payload: ForgotPasswordRequest, db: DB):
    """Initiate password reset flow. Prints link to console."""
    message = {"message": "If an account with that email exists, a reset link has been sent."}
    # Over the per-account limit: answer the same way but send nothing, so
    # the limit can't be used to find out which emails have accounts.
    if account_is_locked("reset", payload.email, ACCOUNT_RESET_REQUESTS):
        return message
    record_account_attempt("reset", payload.email, ACCOUNT_RESET_REQUESTS)
    service = AuthService(db)
    await service.forgot_password(payload)
    return {"message": "If an account with that email exists, a reset link has been sent."}


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(payload: ResetPasswordRequest, db: DB):
    """Reset password using a token."""
    service = AuthService(db)
    await service.reset_password(payload)


@router.post("/login", response_model=dict)
@limiter.limit("5/minute")
async def login(request: Request, payload: LoginRequest, response: Response, db: DB):
    """Authenticate with email + password.
    If MFA is enabled: returns {mfa_required: true, mfa_token: "..."}.
    Frontend must call POST /auth/mfa/validate with the mfa_token and TOTP code.

    If MFA is not enabled: returns standard TokenResponse fields. For a
    browser the refresh token never appears in the body — it's set as an
    httpOnly cookie. A native client (no Origin header, e.g. the desktop
    app's cloud sync) also gets it as `refresh_token` in the body, since it
    has no cookie jar; see is_native_client.
    """

    raise_if_account_locked("login", payload.email, ACCOUNT_LOGIN_FAILURES)
    service = AuthService(db)
    try:
        user, org, token_or_mfa, mfa_required = await service.login(payload, response)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            record_account_attempt("login", payload.email, ACCOUNT_LOGIN_FAILURES)
        raise

    if mfa_required:
        return {
            "mfa_required": True,
            "mfa_token": token_or_mfa,
        }

    body = {
        "mfa_required": False,
        "access_token": token_or_mfa.access_token,
        "token_type": "bearer",
        "expires_in": token_or_mfa.expires_in,
    }
    if is_native_client(request):
        body["refresh_token"] = token_or_mfa.refresh_token
    return body


async def _refresh_token_from_body(request: Request) -> str | None:
    """`{"refresh_token": "..."}` from a native client's JSON body, if any."""
    try:
        data = await request.json()
    except ValueError:
        return None
    token = data.get("refresh_token") if isinstance(data, dict) else None
    return token if isinstance(token, str) and token else None


@router.post("/refresh", response_model=dict)
async def refresh(request: Request, response: Response, db: DB):
    """Exchange a refresh token for a new access token (and rotate it).

    Browsers send no body: the token travels only as the httpOnly
    `refresh_token` cookie set by /auth/login et al. A native client with
    no cookie jar (the desktop app's cloud sync) sends
    `{"refresh_token": "..."}` instead, and gets the rotated one back in
    the body. Only a request without an Origin header may use the body, so
    a web page never handles a refresh token itself.
    """
    refresh_token = request.cookies.get("refresh_token")
    from_body = False
    if not refresh_token and is_native_client(request):
        refresh_token = await _refresh_token_from_body(request)
        from_body = refresh_token is not None
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No refresh token cookie present")
    service = AuthService(db)
    tokens = await service.refresh(refresh_token, response)
    body = tokens.model_dump()
    if from_body:
        body["refresh_token"] = tokens.refresh_token
    return body


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response):
    """Clear the refresh-token cookie for this browser. Does not revoke the
    token server-side (see /auth/logout-everywhere for that) — it's just
    this session choosing to stop using it."""
    clear_refresh_cookie(response)


# ─── Google OAuth sign-in ─────────────────────────────────────────────────────


GOOGLE_STATE_COOKIE = "google_oauth_state"


@router.get("/google/login")
async def google_login(request: Request):
    """
    Redirect the user to Google's OAuth consent screen.
    Use this as the href for your "Sign in with Google" button.

    On success Google redirects to /auth/google/callback.
    """
    import secrets as _secrets

    from app.services.google_signin_service import GoogleSignInService

    if not (settings.google_client_id and settings.google_signin_redirect_uri):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not set up on this server.",
        )

    state = _secrets.token_urlsafe(16)
    service = GoogleSignInService(None)  # no db needed for URL generation
    url = service.get_authorization_url(state=state)
    redirect = RedirectResponse(url=url)
    # Bind the OAuth state to this browser so the callback can reject a
    # code that was started in someone else's browser (login CSRF).
    redirect.set_cookie(
        key=GOOGLE_STATE_COOKIE,
        value=state,
        max_age=600,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return redirect


@router.get("/google/callback")
async def google_callback(request: Request, code: str, state: str = "", db: DB = None):
    """
    Google OAuth callback — exchanges code for user info, upserts account.

    Redirects to frontend with:
      /login?tokens=<base64-encoded-json>   — existing user, login complete
      /onboarding?provisional=<token>       — new user, needs org setup

    The frontend decodes the access token from the URL; the refresh token
    is set directly on this redirect as an httpOnly cookie (never in the
    URL), which is why the redirect object is built before returning.
    """
    import base64
    import json
    import secrets as _secrets

    from fastapi.responses import RedirectResponse as Redirect

    from app.core.security import set_refresh_cookie
    from app.services.google_signin_service import GoogleSignInService

    frontend = __import__("app.core.config", fromlist=["settings"]).settings.frontend_url

    expected_state = request.cookies.get(GOOGLE_STATE_COOKIE, "")
    if not state or not expected_state or not _secrets.compare_digest(state, expected_state):
        failed = Redirect(url=f"{frontend}/#/login?error=google_state")
        failed.delete_cookie(GOOGLE_STATE_COOKIE, path="/")
        return failed

    service = GoogleSignInService(db)
    user, org, access_token, refresh_token, expires_in, is_new = await service.exchange_code_and_login(code, state)

    if is_new:
        # New user — redirect to onboarding with provisional token. No
        # refresh token involved yet (not a real session until org setup).
        onboarding = Redirect(url=f"{frontend}/?provisional={access_token}#/onboarding")
        onboarding.delete_cookie(GOOGLE_STATE_COOKIE, path="/")
        return onboarding

    # Existing user — access token travels in the URL (short-lived, 30 min);
    # refresh token goes on the cookie, set on this exact redirect object.
    token_payload = base64.urlsafe_b64encode(
        json.dumps(
            {
                "access_token": access_token,
                "expires_in": expires_in,
            }
        ).encode()
    ).decode()
    redirect = Redirect(url=f"{frontend}/?tokens={token_payload}#/login")
    redirect.delete_cookie(GOOGLE_STATE_COOKIE, path="/")
    set_refresh_cookie(redirect, refresh_token)
    return redirect


class CompleteGoogleSignupRequest(BaseModel):
    provisional_token: str
    org_name: str


@router.post("/google/complete-signup", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
async def complete_google_signup(payload: CompleteGoogleSignupRequest, response: Response, db: DB):
    """
    Complete org creation for new Google OAuth users.
    Called from the onboarding page after the user enters their firm name.

    Accepts the provisional_token from the /auth/google/callback redirect.
    Returns full tokens + org details on success.
    """
    from fastapi import HTTPException

    from app.core.security import decode_token

    try:
        claims = decode_token(payload.provisional_token)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid or expired provisional token")

    if claims.get("type") != "google_provisional":
        raise HTTPException(status_code=401, detail="Token is not a Google provisional token")

    user_id = uuid.UUID(claims["sub"])
    service = __import__("app.services.google_signin_service", fromlist=["GoogleSignInService"]).GoogleSignInService(db)
    user, org, tokens = await service.complete_signup(user_id, payload.org_name, response)

    return RegisterResponse(
        user=UserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role="admin",
            is_active=user.is_active,
            is_verified=user.is_verified,
            created_at=user.created_at,
        ),
        organisation=OrgResponse.model_validate(org),
        tokens=tokens,
    )


# ─── MFA ──────────────────────────────────────────────────────────────────────


class MFACodeRequest(BaseModel):
    code: str


class MFAValidateRequest(BaseModel):
    mfa_token: str
    code: str


@router.post("/mfa/setup", response_model=dict)
async def mfa_setup(current_user: AuthUser, db: DB):
    """
    Initiate MFA setup. Returns a QR code SVG and otpauth URI.
    The user scans the QR in their authenticator app, then calls /auth/mfa/verify
    with the 6-digit code to activate.
    MFA is optional — any role can enable it.
    """
    from app.services.mfa_service import MFAService

    service = MFAService(db)
    return await service.setup(current_user.user_id)


@router.post("/mfa/verify", response_model=dict)
async def mfa_verify(payload: MFACodeRequest, current_user: AuthUser, db: DB):
    """
    Verify the first TOTP code and activate MFA.
    Returns 8 single-use backup codes — show once, store securely.
    """
    from app.services.mfa_service import MFAService

    service = MFAService(db)
    return await service.verify_and_enable(current_user.user_id, payload.code)


@router.post("/mfa/validate", response_model=dict)
@limiter.limit("5/minute")
async def mfa_validate(request: Request, payload: MFAValidateRequest, response: Response, db: DB):
    """
    Step 2 of login when MFA is required.
    Submit the mfa_token from /auth/login + the 6-digit TOTP code.
    Returns the access token; the refresh token is set as an httpOnly cookie.
    """
    import uuid

    from sqlalchemy import select

    from app.models.user import User
    from app.services.auth_service import _build_tokens
    from app.services.mfa_service import MFAService

    service = MFAService(db)
    claims = MFAService.decode_mfa_pending_token(payload.mfa_token)
    user_id = uuid.UUID(claims["sub"])
    org_id = uuid.UUID(claims["org_id"])
    role = claims["role"]

    raise_if_account_locked("mfa", str(user_id), ACCOUNT_MFA_FAILURES)
    try:
        await service.validate_login_code(user_id, payload.code)
    except HTTPException:
        record_account_attempt("mfa", str(user_id), ACCOUNT_MFA_FAILURES)
        raise

    user_result = await db.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one()
    tokens = _build_tokens(user_id, org_id, role, user.token_version, response)

    return {
        "access_token": tokens.access_token,
        "token_type": "bearer",
        "expires_in": tokens.expires_in,
        "mfa_required": False,
    }


@router.post("/mfa/disable", status_code=status.HTTP_204_NO_CONTENT)
async def mfa_disable(payload: MFACodeRequest, current_user: AuthUser, db: DB):
    """
    Disable MFA. Requires current TOTP code or a backup code to confirm.
    """
    from app.services.mfa_service import MFAService

    service = MFAService(db)
    await service.disable(current_user.user_id, payload.code)


@router.post("/mfa/backup-codes/regenerate", response_model=dict)
async def mfa_regenerate_backup_codes(payload: MFACodeRequest, current_user: AuthUser, db: DB):
    """
    Regenerate backup codes. Requires current TOTP code. Old codes are invalidated.
    """
    from app.services.mfa_service import MFAService

    service = MFAService(db)
    codes = await service.regenerate_backup_codes(current_user.user_id, payload.code)
    return {
        "backup_codes": codes,
        "warning": "Previous backup codes have been invalidated.",
    }


@router.get("/mfa/status", response_model=dict)
async def mfa_status(current_user: AuthUser, db: DB):
    """Return whether MFA is enabled for the current user."""
    from sqlalchemy import select

    from app.models.user import User

    result = await db.execute(select(User).where(User.id == current_user.user_id))
    user = result.scalar_one()
    return {
        "mfa_enabled": user.mfa_enabled,
        "backup_codes_remaining": len(user.mfa_backup_codes) if user.mfa_backup_codes else 0,
    }


# ─── Current user / profile ───────────────────────────────────────────────────


@router.get("/me", response_model=UserResponse)
async def me(current_user: AuthUser, db: DB):
    """Return the currently authenticated user's profile."""
    from sqlalchemy import select

    from app.models.user import OrganisationMember, User

    result = await db.execute(select(User).where(User.id == current_user.user_id))
    user = result.scalar_one()
    mem_result = await db.execute(
        select(OrganisationMember).where(
            OrganisationMember.user_id == current_user.user_id,
            OrganisationMember.organisation_id == current_user.org_id,
        )
    )
    membership = mem_result.scalar_one()
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        title=user.title,
        role=membership.role,
        is_active=user.is_active,
        is_verified=user.is_verified,
        created_at=user.created_at,
    )


@router.get("/me/notification-preferences", response_model=NotificationPreferences)
async def get_notification_preferences(current_user: AuthUser, db: DB):
    """Return the current user's email notification preferences."""
    service = AuthService(db)
    return await service.get_notification_preferences(current_user.user_id)


@router.patch("/me/notification-preferences", response_model=NotificationPreferences)
async def update_notification_preferences(
    payload: UpdateNotificationPreferencesRequest,
    current_user: AuthUser,
    db: DB,
):
    """Update one or more of the current user's email notification preferences."""
    service = AuthService(db)
    return await service.update_notification_preferences(current_user.user_id, payload.model_dump())


@router.patch("/me", response_model=UserResponse)
async def update_profile(payload: UpdateProfileRequest, current_user: AuthUser, db: DB):
    """Update the current user's name or email."""
    from sqlalchemy import select

    from app.models.user import OrganisationMember

    service = AuthService(db)
    user = await service.update_profile(current_user.user_id, payload)

    mem_result = await db.execute(
        select(OrganisationMember).where(
            OrganisationMember.user_id == current_user.user_id,
            OrganisationMember.organisation_id == current_user.org_id,
        )
    )
    membership = mem_result.scalar_one()
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        title=user.title,
        role=membership.role,
        is_active=user.is_active,
        is_verified=user.is_verified,
        created_at=user.created_at,
    )


@router.post("/me/change-password", response_model=TokenResponse)
async def change_password(payload: ChangePasswordRequest, current_user: AuthUser, response: Response, db: DB):
    """
    Change the current user's password. Every other session is signed out
    at once; this one gets a fresh token pair (new access token in the
    body, new refresh cookie) so the user stays signed in here.
    """
    service = AuthService(db)
    return await service.change_password(current_user, payload, response)


@router.post("/logout-everywhere", response_model=TokenResponse)
async def logout_everywhere(current_user: AuthUser, response: Response, db: DB):
    """
    Sign out every other session for the current user (e.g. a lost device
    or a suspected compromise). Their access and refresh tokens stop working
    immediately; this session gets a fresh token pair.
    """
    service = AuthService(db)
    return await service.logout_everywhere(current_user, response)


# ─── Organisation ─────────────────────────────────────────────────────────────


@router.get("/organisation", response_model=OrgResponse)
async def get_organisation(current_user: AuthUser, db: DB):
    """Get the current organisation's profile."""
    from sqlalchemy import func, select

    from app.models.user import OrganisationMember

    service = AuthService(db)
    org = await service.get_organisation(current_user.org_id)
    member_count = await db.scalar(
        select(func.count())
        .select_from(OrganisationMember)
        .where(OrganisationMember.organisation_id == current_user.org_id)
    )
    response = OrgResponse.model_validate(org)
    response.member_count = int(member_count or 0)
    return response


@router.patch("/organisation", response_model=OrgResponse)
async def update_organisation(payload: UpdateOrgRequest, current_user: AdminUser, db: DB):
    """Update organisation name. Admin only."""
    service = AuthService(db)
    org = await service.update_organisation(current_user.org_id, payload)
    return OrgResponse.model_validate(org)


_LOGO_MAX_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB — a logo, not a document
_LOGO_ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg"}


@router.post("/organisation/logo", response_model=OrgResponse)
async def upload_organisation_logo(
    current_user: AdminUser,
    db: DB,
    file: UploadFile = File(...),
):
    """
    Upload (or replace) the organisation's logo. Admin only.
    Uses local filesystem storage when LOCAL_STORAGE_DIR is set (desktop
    build), otherwise Supabase Storage — returns 503 if neither is
    configured (see LocalStorageService/SupabaseStorageService).
    """
    filename, file_bytes = await _read_branding_image(file, "Logo")
    storage = LocalStorageService() if settings.is_local_storage_configured else SupabaseStorageService()
    logo_url = await storage.upload_logo(
        org_id=current_user.org_id,
        file_bytes=file_bytes,
        filename=filename,
        mime_type=file.content_type or "image/png",
    )

    service = AuthService(db)
    org = await service.set_organisation_logo(current_user.org_id, logo_url)
    return OrgResponse.model_validate(org)


@router.post("/organisation/letterhead", response_model=OrgResponse)
async def upload_organisation_letterhead(
    current_user: AdminUser,
    db: DB,
    file: UploadFile = File(...),
):
    """
    Upload (or replace) the letterhead image printed across the top of every
    invoice in place of the standard header. Admin only. Same storage and
    limits as the logo.
    """
    filename, file_bytes = await _read_branding_image(file, "Letterhead")
    storage = SupabaseStorageService()
    url = await storage.upload_logo(
        org_id=current_user.org_id,
        file_bytes=file_bytes,
        filename=filename,
        mime_type=file.content_type or "image/png",
        name="letterhead",
    )
    service = AuthService(db)
    org = await service.set_organisation_letterhead(current_user.org_id, url)
    return OrgResponse.model_validate(org)


@router.delete("/organisation/letterhead", response_model=OrgResponse)
async def remove_organisation_letterhead(current_user: AdminUser, db: DB):
    """Stop using the letterhead image; invoices go back to the standard header. Admin only."""
    service = AuthService(db)
    org = await service.set_organisation_letterhead(current_user.org_id, None)
    return OrgResponse.model_validate(org)


async def _read_branding_image(file: UploadFile, label: str) -> tuple[str, bytes]:
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(file_bytes) > _LOGO_MAX_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"{label} exceeds maximum size of 5 MB (got {len(file_bytes) / 1024 / 1024:.1f} MB).",
        )

    filename = file.filename or ""
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in _LOGO_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported file type '{ext or 'unknown'}'. Allowed: .png, .jpg, .jpeg",
        )
    validate_upload(filename, file_bytes)
    return filename, file_bytes


# ─── Member management ────────────────────────────────────────────────────────


@router.get("/members", response_model=list[MemberResponse])
async def list_members(current_user: AuthUser, db: DB):
    """List all members of the current organisation."""
    service = AuthService(db)
    members = await service.list_members(current_user.org_id)
    return [MemberResponse(**m) for m in members]


@router.post("/invite", response_model=dict, status_code=status.HTTP_201_CREATED)
async def invite(payload: InviteRequest, current_user: AdminUser, db: DB):
    """Invite a new user to the organisation. Admin only."""
    service = AuthService(db)
    user, invite_url = await service.invite(
        data=payload,
        org_id=current_user.org_id,
        invited_by=current_user.user_id,
        # data=payload, org_id=current_user.org_id, invited_by=current_user.user_id,
    )
    return {
        "message": f"Invite sent to {user.email}",
        "user_id": str(user.id),
        "invite_url": invite_url,
    }
    return {"message": f"Invite sent to {user.email}", "user_id": str(user.id), "invite_url": invite_url}


@router.post("/members/{user_id}/resend-invite", response_model=dict)
async def resend_invite(user_id: uuid.UUID, current_user: AdminUser, db: DB):
    """
    Resend an invite to a pending member whose invite has expired.
    Admin only.
    """
    service = AuthService(db)
    user, invite_url = await service.resend_invite(user_id, current_user.org_id)
    return {
        "message": f"Invite resent to {user.email}",
        "invite_url": invite_url,
    }
    return {"message": f"Invite resent to {user.email}", "invite_url": invite_url}


@router.patch("/members/{user_id}/role", response_model=MemberResponse)
async def update_member_role(
    user_id: uuid.UUID,
    payload: UpdateMemberRoleRequest,
    current_user: AdminUser,
    db: DB,
):
    """Change a member's role (admin/member/viewer). Admin only. Cannot change own role."""
    # async def update_member_role(user_id: uuid.UUID, payload: UpdateMemberRoleRequest, current_user: AdminUser, db: DB):
    service = AuthService(db)
    member = await service.update_member_role(
        target_user_id=user_id,
        org_id=current_user.org_id,
        requesting_user_id=current_user.user_id,
        data=payload,
    )
    return MemberResponse(**member)


@router.delete("/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(user_id: uuid.UUID, current_user: AdminUser, db: DB):
    """
    Remove a member from the organisation. Admin only.
    If the user has no other org memberships, their account is deactivated.
    Cannot remove yourself.
    """
    service = AuthService(db)
    await service.remove_member(
        target_user_id=user_id,
        org_id=current_user.org_id,
        requesting_user_id=current_user.user_id,
    )


@router.get("/invite-check", response_model=dict)
async def invite_check(token: str, db: DB):
    """
    Check an invite token before accepting it.
    Returns whether the invitee already has an active account (no password needed),
    their name/email for display, and the inviting organisation's name/logo so the
    accept-invite screen can show which firm they're joining.
    """
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.core.security import token_lookup_values
    from app.models.organisation import Organisation
    from app.models.user import OrganisationMember, User

    result = await db.execute(select(User).where(User.invite_token.in_(token_lookup_values(token))))
    user = result.scalar_one_or_none()

    if not user:
        from fastapi import HTTPException
        from fastapi import status as http_status

        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Invalid invite token")

    if user.invite_expires_at and user.invite_expires_at < datetime.now(timezone.utc):
        from fastapi import HTTPException
        from fastapi import status as http_status

        raise HTTPException(status_code=http_status.HTTP_410_GONE, detail="Invite token has expired")

    # Same "most recently added membership" heuristic as accept_invite() uses
    # to resolve which org this specific invite is for.
    org_name: str | None = None
    org_logo_url: str | None = None
    membership_result = await db.execute(
        select(OrganisationMember)
        .where(OrganisationMember.user_id == user.id)
        .order_by(OrganisationMember.joined_at.desc())
        .limit(1)
    )
    membership = membership_result.scalar_one_or_none()
    if membership:
        org_result = await db.execute(select(Organisation).where(Organisation.id == membership.organisation_id))
        org = org_result.scalar_one_or_none()
        if org:
            org_name = org.name
            org_logo_url = org.logo_url

    return {
        "email": user.email,
        "full_name": user.full_name,
        "needs_password": not user.is_active,
        "org_name": org_name,
        "org_logo_url": org_logo_url,
    }


@router.post("/accept-invite", response_model=TokenResponse)
async def accept_invite(payload: AcceptInviteRequest, response: Response, db: DB):
    """Accept an invite token, set password, and log in immediately."""
    service = AuthService(db)
    _, _, tokens = await service.accept_invite(payload, response)
    return tokens


@router.get("/my-orgs", response_model=list[dict])
async def my_orgs(current_user: AuthUser, db: DB):
    """Return all organisations the current user belongs to, with their role in each."""
    from sqlalchemy import select

    from app.models.organisation import Organisation
    from app.models.user import OrganisationMember

    rows = (
        await db.execute(
            select(Organisation, OrganisationMember)
            .join(OrganisationMember, OrganisationMember.organisation_id == Organisation.id)
            .where(OrganisationMember.user_id == current_user.user_id)
            .order_by(OrganisationMember.joined_at)
        )
    ).all()

    return [
        {
            "id": str(org.id),
            "name": org.name,
            "slug": org.slug,
            "plan": org.plan,
            "role": member.role.value,
            "is_current": org.id == current_user.org_id,
        }
        for org, member in rows
    ]


class SwitchOrgRequest(BaseModel):
    org_id: uuid.UUID


@router.post("/switch-org", response_model=TokenResponse)
async def switch_org(payload: SwitchOrgRequest, current_user: AuthUser, response: Response, db: DB):
    """
    Issue a new token pair scoped to a different organisation the user belongs to.
    The frontend replaces its stored access token with the response; the
    refresh cookie is rotated to match.
    """
    from sqlalchemy import select

    from app.models.user import OrganisationMember, User
    from app.services.auth_service import _build_tokens

    result = await db.execute(
        select(OrganisationMember).where(
            OrganisationMember.user_id == current_user.user_id,
            OrganisationMember.organisation_id == payload.org_id,
        )
    )
    membership = result.scalar_one_or_none()
    if not membership:
        from fastapi import HTTPException

        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of that organisation")

    user_result = await db.execute(select(User).where(User.id == current_user.user_id))
    user = user_result.scalar_one()

    return _build_tokens(current_user.user_id, payload.org_id, membership.role.value, user.token_version, response)
