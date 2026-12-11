# backend/app/schemas/auth.py
import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, PrivateAttr, field_validator


def _validate_password_strength(v: str) -> str:
    if not any(c.isupper() for c in v):
        raise ValueError("Password must contain at least one uppercase letter")
    if not any(c.isdigit() for c in v):
        raise ValueError("Password must contain at least one digit")
    if not any(not c.isalnum() for c in v):
        raise ValueError("Password must contain at least one special character")
    return v


# ─── Register ────────────────────────────────────────────────────────────────


class RegisterRequest(BaseModel):
    org_name: str = Field(..., min_length=2, max_length=255)
    full_name: str = Field(..., min_length=2, max_length=255)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=100)

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return _validate_password_strength(v)

    @field_validator("org_name")
    @classmethod
    def strip_org_name(cls, v: str) -> str:
        return v.strip()


# ─── Login ───────────────────────────────────────────────────────────────────


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    """
    Deliberately has no refresh_token field — it must never appear in a
    JSON body. Refresh tokens travel only as an httpOnly cookie, set
    directly on the Response by app.core.security.set_refresh_cookie.

    The one exception is a native (non-browser) client such as the desktop
    app's cloud sync, which has no cookie jar: the API layer copies
    `refresh_token` (a private attribute, never serialised on its own) into
    the body for those only. See app.core.security.is_native_client.
    """

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    _refresh_token: str | None = PrivateAttr(default=None)

    @property
    def refresh_token(self) -> str | None:
        return self._refresh_token


# ─── Invite ──────────────────────────────────────────────────────────────────


class InviteRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=255)
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")


class AcceptInviteRequest(BaseModel):
    token: str
    # Optional for users who already have an active account being added to a new org.
    password: str | None = Field(default=None, min_length=8, max_length=100)

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return _validate_password_strength(v)


# ─── Member management ────────────────────────────────────────────────────────


class UpdateMemberRoleRequest(BaseModel):
    role: str = Field(..., pattern="^(admin|member|viewer)$")


class UpdateProfileRequest(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=255)
    # Empty string clears the title (greet by name only).
    title: str | None = Field(None, max_length=30)
    email: EmailStr | None = None


class NotificationPreferences(BaseModel):
    matter_updates: bool
    task_assigned: bool
    task_due_soon: bool
    calendar_event_due: bool
    document_shared: bool
    weekly_digest: bool
    marketing_emails: bool


class UpdateNotificationPreferencesRequest(BaseModel):
    matter_updates: bool | None = None
    task_assigned: bool | None = None
    task_due_soon: bool | None = None
    calendar_event_due: bool | None = None
    document_shared: bool | None = None
    weekly_digest: bool | None = None
    marketing_emails: bool | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=100)

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return _validate_password_strength(v)


# ─── Password reset ──────────────────────────────────────────────────────────


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    password: str = Field(..., min_length=8, max_length=100)

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return _validate_password_strength(v)


# ─── Organisation management ─────────────────────────────────────────────────


class UpdateOrgRequest(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=255)
    tin: str | None = Field(None, max_length=50)
    vat_reg_no: str | None = Field(None, max_length=50)
    address: str | None = None
    phone: str | None = Field(None, max_length=50)
    website: str | None = Field(None, max_length=255)
    bank_name: str | None = Field(None, max_length=100)
    bank_account_name: str | None = Field(None, max_length=255)
    # Empty string clears the field; otherwise digits only (NUBAN is 10).
    bank_account_number: str | None = Field(None, pattern=r"^(\d{6,20})?$")
    invoice_terms: str | None = Field(None, max_length=2000)
    # Empty string clears the field (back to the Lawmate default colour).
    brand_color: str | None = Field(None, pattern=r"^(#[0-9a-fA-F]{6})?$")
    # Empty string clears the field (back to MAT-{YYYY}-{NNNN}).
    matter_ref_pattern: str | None = Field(None, max_length=50)
    # IANA zone name; empty string clears it (back to Africa/Lagos).
    timezone: str | None = Field(None, max_length=64)

    @field_validator("matter_ref_pattern")
    @classmethod
    def ref_pattern_has_sequence(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return v
        import re

        if not re.search(r"\{N+\}", v):
            raise ValueError("The reference pattern needs a number part such as {NNNN}.")
        return v

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return v
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(v.strip())
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown time zone.")
        return v


# ─── Responses ───────────────────────────────────────────────────────────────


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    title: str | None = None
    role: str
    is_active: bool
    is_verified: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class MemberResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    is_verified: bool
    joined_at: datetime
    has_pending_invite: bool = False

    model_config = {"from_attributes": True}


class OrgResponse(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    plan: str
    is_active: bool
    tin: str | None = None
    vat_reg_no: str | None = None
    logo_url: str | None = None
    letterhead_url: str | None = None
    address: str | None = None
    phone: str | None = None
    website: str | None = None
    bank_name: str | None = None
    bank_account_name: str | None = None
    bank_account_number: str | None = None
    invoice_terms: str | None = None
    brand_color: str | None = None
    matter_ref_pattern: str | None = None
    timezone: str | None = None
    created_at: datetime
    # Active members; only filled in by GET /auth/organisation.
    member_count: int | None = None

    model_config = {"from_attributes": True}


class RegisterResponse(BaseModel):
    user: UserResponse
    organisation: OrgResponse
    tokens: TokenResponse
