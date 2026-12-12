# backend/app/services/auth_service.py
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    set_refresh_cookie,
    token_lookup_values,
    verify_password,
)
from app.models.organisation import Organisation
from app.models.user import OrganisationMember, User, UserRole
from app.schemas.auth import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    InviteRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
    UpdateMemberRoleRequest,
    UpdateOrgRequest,
    UpdateProfileRequest,
)


def _make_slug(name: str) -> str:
    import re

    slug = name.lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    slug = slug.strip("-")
    return slug[:80]


def _build_tokens(
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    role: str,
    token_version: int,
    response: Response,
) -> TokenResponse:
    """Mints an access/refresh pair, sets the refresh token as an httpOnly
    cookie on `response`, and returns only the access token for the body."""
    access_token = create_access_token(
        subject=str(user_id),
        org_id=str(org_id),
        role=role,
        token_version=token_version,
    )
    refresh_token = create_refresh_token(
        subject=str(user_id),
        org_id=str(org_id),
        token_version=token_version,
    )
    set_refresh_cookie(response, refresh_token)
    tokens = TokenResponse(
        access_token=access_token,
        expires_in=settings.access_token_expire_minutes * 60,
    )
    # Not serialised: the API layer hands it out only to native clients.
    tokens._refresh_token = refresh_token
    return tokens


class AuthService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ── Register ──────────────────────────────────────────────────────────

    async def register(self, data: RegisterRequest, response: Response) -> tuple[User, Organisation, TokenResponse]:
        existing = await self.db.execute(select(User).where(User.email == data.email.lower()))
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists",
            )

        base_slug = _make_slug(data.org_name)
        slug = base_slug
        counter = 1
        while True:
            taken = await self.db.execute(select(Organisation).where(Organisation.slug == slug))
            if not taken.scalar_one_or_none():
                break
            slug = f"{base_slug}-{counter}"
            counter += 1

        import datetime as dt
        from datetime import timezone as tz

        trial_ends = dt.datetime.now(tz.utc) + dt.timedelta(days=settings.trial_days)
        org = Organisation(
            name=data.org_name.strip(),
            slug=slug,
            plan="free",
            trial_ends_at=trial_ends,
            trial_used=False,
        )
        self.db.add(org)
        await self.db.flush()

        user = User(
            email=data.email.lower(),
            hashed_password=hash_password(data.password),
            full_name=data.full_name.strip(),
            is_active=True,
            is_verified=True,
        )
        self.db.add(user)
        await self.db.flush()

        membership = OrganisationMember(
            organisation_id=org.id,
            user_id=user.id,
            role=UserRole.admin,
        )
        self.db.add(membership)
        await self.db.commit()
        await self.db.refresh(user)
        await self.db.refresh(org)

        tokens = _build_tokens(user.id, org.id, UserRole.admin, user.token_version, response)
        return user, org, tokens

    # ── Login ─────────────────────────────────────────────────────────────

    async def login(self, data: LoginRequest, response: Response) -> tuple[User, Organisation, TokenResponse]:
        result = await self.db.execute(select(User).where(User.email == data.email.lower()))
        user = result.scalar_one_or_none()

        if not user or not user.hashed_password:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )
        if not verify_password(data.password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is deactivated",
            )

        mem_result = await self.db.execute(
            select(OrganisationMember)
            .where(OrganisationMember.user_id == user.id)
            .order_by(OrganisationMember.joined_at)
            .limit(1)
        )
        membership = mem_result.scalar_one_or_none()
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User is not a member of any organisation",
            )

        org_result = await self.db.execute(select(Organisation).where(Organisation.id == membership.organisation_id))
        org = org_result.scalar_one_or_none()
        if not org or not org.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Organisation not found or inactive",
            )

        # If MFA is enabled, return a short-lived pending token instead of full access
        if user.mfa_enabled:
            from app.services.mfa_service import MFAService

            mfa_token = MFAService.create_mfa_pending_token(user.id, org.id, membership.role)
            return user, org, mfa_token, True  # mfa_required=True

        tokens = _build_tokens(user.id, org.id, membership.role, user.token_version, response)
        return user, org, tokens, False  # mfa_required=False

    # ── Refresh ───────────────────────────────────────────────────────────

    async def refresh(self, refresh_token: str, response: Response) -> TokenResponse:
        try:
            payload = decode_token(refresh_token)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token",
            )

        if payload.get("type") != "refresh":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token is not a refresh token",
            )

        user_id = uuid.UUID(payload["sub"])
        org_id = uuid.UUID(payload["org_id"])

        user_result = await self.db.execute(select(User).where(User.id == user_id))
        user = user_result.scalar_one_or_none()
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found or inactive",
            )

        if payload.get("tv", 0) != user.token_version:
            # Token predates a password change / "log out everywhere" —
            # reject even though the JWT itself hasn't expired yet.
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has been revoked. Please log in again.",
            )

        mem_result = await self.db.execute(
            select(OrganisationMember).where(
                OrganisationMember.user_id == user_id,
                OrganisationMember.organisation_id == org_id,
            )
        )
        membership = mem_result.scalar_one_or_none()
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Membership not found",
            )

        return _build_tokens(user_id, org_id, membership.role, user.token_version, response)

    # ── Invite ────────────────────────────────────────────────────────────

    async def invite(
        self,
        data: InviteRequest,
        org_id: uuid.UUID,
        invited_by: uuid.UUID,
    ) -> tuple[User, str]:
        from app.services.billing_service import BillingService

        await BillingService(self.db).check_seat_limit(org_id)

        existing_user = await self.db.execute(select(User).where(User.email == data.email.lower()))
        user = existing_user.scalar_one_or_none()

        if user:
            already_member = await self.db.execute(
                select(OrganisationMember).where(
                    OrganisationMember.user_id == user.id,
                    OrganisationMember.organisation_id == org_id,
                )
            )
            if already_member.scalar_one_or_none():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="User is already a member of this organisation",
                )

        invite_token = secrets.token_urlsafe(32)
        invite_expires = datetime.now(timezone.utc) + timedelta(days=7)

        if not user:
            user = User(
                email=data.email.lower(),
                full_name=data.full_name.strip(),
                is_active=False,
                is_verified=False,
                invite_token=hash_token(invite_token),
                invite_expires_at=invite_expires,
            )
            self.db.add(user)
        else:
            user.invite_token = hash_token(invite_token)
            user.invite_expires_at = invite_expires

        await self.db.flush()

        membership = OrganisationMember(
            organisation_id=org_id,
            user_id=user.id,
            role=UserRole(data.role),
        )
        self.db.add(membership)
        await self.db.commit()
        await self.db.refresh(user)

        invite_url = f"{settings.frontend_url}/#/accept-invite?token={invite_token}"

        # Look up inviter's name and org name for the email
        inviter_result = await self.db.execute(select(User).where(User.id == invited_by))
        inviter = inviter_result.scalar_one_or_none()
        inviter_name = inviter.full_name if inviter else "Your team"

        org_result = await self.db.execute(select(Organisation).where(Organisation.id == org_id))
        org = org_result.scalar_one_or_none()

        from app.services.email_service import send_invite_email

        await send_invite_email(
            to=data.email,
            name=data.full_name.strip(),
            invited_by=inviter_name,
            role=data.role,
            invite_url=invite_url,
            org_name=org.name if org else "Lawmate",
        )
        return user, invite_url

    # ── Resend invite ─────────────────────────────────────────────────────

    async def resend_invite(self, user_id: uuid.UUID, org_id: uuid.UUID) -> tuple[User, str]:
        result = await self.db.execute(
            select(User, OrganisationMember)
            .join(OrganisationMember, OrganisationMember.user_id == User.id)
            .where(
                User.id == user_id,
                OrganisationMember.organisation_id == org_id,
                User.is_active == False,
            )
        )
        row = result.first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Pending member not found",
            )

        user, _ = row
        invite_token = secrets.token_urlsafe(32)
        user.invite_token = hash_token(invite_token)
        user.invite_expires_at = datetime.now(timezone.utc) + timedelta(days=7)

        await self.db.commit()
        await self.db.refresh(user)

        invite_url = f"{settings.frontend_url}/#/accept-invite?token={invite_token}"

        org_result = await self.db.execute(select(Organisation).where(Organisation.id == org_id))
        org = org_result.scalar_one_or_none()

        from app.services.email_service import send_invite_email

        await send_invite_email(
            to=user.email,
            name=user.full_name,
            invited_by="Your team",
            role="member",
            invite_url=invite_url,
            org_name=org.name if org else "Lawmate",
        )
        return user, invite_url

    # ── Accept invite ─────────────────────────────────────────────────────

    async def accept_invite(
        self, data: AcceptInviteRequest, response: Response
    ) -> tuple[User, Organisation, TokenResponse]:
        result = await self.db.execute(select(User).where(User.invite_token.in_(token_lookup_values(data.token))))
        user = result.scalar_one_or_none()

        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invalid invite token",
            )
        if user.invite_expires_at and user.invite_expires_at < datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="Invite token has expired",
            )

        # Only set password/activate for new accounts.
        # Existing active users are just joining a new org — don't touch their credentials.
        if not user.is_active:
            if not data.password:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Password is required to activate your account.",
                )
            user.hashed_password = hash_password(data.password)
            user.is_active = True
            user.is_verified = True

        user.invite_token = None
        user.invite_expires_at = None
        await self.db.flush()

        # Find the membership that was just created by this invite (most recently added,
        # not yet active). For existing users this is the new org; for new users it's their only one.
        mem_result = await self.db.execute(
            select(OrganisationMember)
            .where(OrganisationMember.user_id == user.id)
            .order_by(OrganisationMember.joined_at.desc())
            .limit(1)
        )
        membership = mem_result.scalar_one_or_none()
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No organisation membership found for this invite",
            )

        org_result = await self.db.execute(select(Organisation).where(Organisation.id == membership.organisation_id))
        org = org_result.scalar_one()

        await self.db.commit()
        await self.db.refresh(user)

        tokens = _build_tokens(user.id, org.id, membership.role, user.token_version, response)
        return user, org, tokens

    # ── List members ──────────────────────────────────────────────────────

    async def list_members(self, org_id: uuid.UUID) -> list[dict]:
        result = await self.db.execute(
            select(User, OrganisationMember)
            .join(OrganisationMember, OrganisationMember.user_id == User.id)
            .where(OrganisationMember.organisation_id == org_id)
            .order_by(OrganisationMember.joined_at)
        )
        rows = result.all()
        return [
            {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "role": member.role,
                "is_active": user.is_active,
                "is_verified": user.is_verified,
                "joined_at": member.joined_at,
                "has_pending_invite": bool(user.invite_token),
            }
            for user, member in rows
        ]

    # ── Update member role ────────────────────────────────────────────────

    async def update_member_role(
        self,
        target_user_id: uuid.UUID,
        org_id: uuid.UUID,
        requesting_user_id: uuid.UUID,
        data: UpdateMemberRoleRequest,
    ) -> dict:
        if target_user_id == requesting_user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot change your own role",
            )

        result = await self.db.execute(
            select(User, OrganisationMember)
            .join(OrganisationMember, OrganisationMember.user_id == User.id)
            .where(
                User.id == target_user_id,
                OrganisationMember.organisation_id == org_id,
            )
        )
        row = result.first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Member not found",
            )

        user, membership = row
        membership.role = UserRole(data.role)

        await self.db.commit()
        await self.db.refresh(membership)

        return {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": membership.role,
            "is_active": user.is_active,
            "is_verified": user.is_verified,
            "joined_at": membership.joined_at,
            "has_pending_invite": bool(user.invite_token),
        }

    # ── Remove member ─────────────────────────────────────────────────────

    async def remove_member(
        self,
        target_user_id: uuid.UUID,
        org_id: uuid.UUID,
        requesting_user_id: uuid.UUID,
    ) -> None:
        if target_user_id == requesting_user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot remove yourself from the organisation",
            )

        result = await self.db.execute(
            select(OrganisationMember).where(
                OrganisationMember.user_id == target_user_id,
                OrganisationMember.organisation_id == org_id,
            )
        )
        membership = result.scalar_one_or_none()
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Member not found",
            )

        # Deactivate user if they have no other memberships
        other_orgs = await self.db.execute(
            select(OrganisationMember).where(
                OrganisationMember.user_id == target_user_id,
                OrganisationMember.organisation_id != org_id,
            )
        )
        if not other_orgs.scalars().first():
            user_result = await self.db.execute(select(User).where(User.id == target_user_id))
            user = user_result.scalar_one_or_none()
            if user:
                user.is_active = False

        await self.db.delete(membership)
        await self.db.commit()

    # ── Update member profile (self) ──────────────────────────────────────

    async def update_profile(
        self,
        user_id: uuid.UUID,
        data: UpdateProfileRequest,
    ) -> User:
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        if data.email and data.email.lower() != user.email:
            existing = await self.db.execute(select(User).where(User.email == data.email.lower()))
            if existing.scalar_one_or_none():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Email already in use",
                )
            user.email = data.email.lower()

        if data.full_name:
            user.full_name = data.full_name.strip()

        if data.title is not None:
            user.title = data.title.strip() or None

        await self.db.commit()
        await self.db.refresh(user)
        return user

    # ── Notification preferences (self) ────────────────────────────────────

    async def get_notification_preferences(self, user_id: uuid.UUID) -> dict:
        from app.services.notification_preferences import get_all_preferences

        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        return get_all_preferences(user)

    async def update_notification_preferences(
        self,
        user_id: uuid.UUID,
        updates: dict,
    ) -> dict:
        from app.services.notification_preferences import get_all_preferences, merge_preferences

        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        user.notification_email_preferences = merge_preferences(user.notification_email_preferences, updates)
        await self.db.commit()
        await self.db.refresh(user)
        return get_all_preferences(user)

    # ── Change password (self) ────────────────────────────────────────────

    async def change_password(self, current_user, data: ChangePasswordRequest, response: Response) -> TokenResponse:
        result = await self.db.execute(select(User).where(User.id == current_user.user_id))
        user = result.scalar_one_or_none()
        if not user or not user.hashed_password:
            raise HTTPException(status_code=404, detail="User not found")

        if not verify_password(data.current_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect",
            )

        user.hashed_password = hash_password(data.new_password)
        user.token_version += 1  # signs out every other session at once
        await self.db.commit()
        return _build_tokens(user.id, current_user.org_id, current_user.role, user.token_version, response)

    # ── Log out everywhere ────────────────────────────────────────────────

    async def logout_everywhere(self, current_user, response: Response) -> TokenResponse:
        result = await self.db.execute(select(User).where(User.id == current_user.user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        user.token_version += 1
        await self.db.commit()
        return _build_tokens(user.id, current_user.org_id, current_user.role, user.token_version, response)

    # ── Update organisation ───────────────────────────────────────────────

    async def update_organisation(
        self,
        org_id: uuid.UUID,
        data: UpdateOrgRequest,
    ) -> Organisation:
        result = await self.db.execute(select(Organisation).where(Organisation.id == org_id))
        org = result.scalar_one_or_none()
        if not org:
            raise HTTPException(status_code=404, detail="Organisation not found")

        if data.name:
            org.name = data.name.strip()
        if data.tin is not None:
            org.tin = data.tin
        if data.vat_reg_no is not None:
            org.vat_reg_no = data.vat_reg_no
        if data.address is not None:
            org.address = data.address
        if data.phone is not None:
            org.phone = data.phone
        if data.website is not None:
            org.website = data.website
        # Invoice payment/branding fields: an empty string clears the value.
        for field in (
            "bank_name",
            "bank_account_name",
            "bank_account_number",
            "invoice_terms",
            "brand_color",
            "matter_ref_pattern",
            "timezone",
        ):
            value = getattr(data, field)
            if value is not None:
                value = value.strip()
                if field == "brand_color":
                    value = value.lower()
                setattr(org, field, value or None)

        await self.db.commit()
        await self.db.refresh(org)
        return org

    async def set_organisation_letterhead(self, org_id: uuid.UUID, letterhead_url: str | None) -> Organisation:
        result = await self.db.execute(select(Organisation).where(Organisation.id == org_id))
        org = result.scalar_one_or_none()
        if not org:
            raise HTTPException(status_code=404, detail="Organisation not found")

        org.letterhead_url = letterhead_url
        await self.db.commit()
        await self.db.refresh(org)
        return org

    async def set_organisation_logo(self, org_id: uuid.UUID, logo_url: str) -> Organisation:
        result = await self.db.execute(select(Organisation).where(Organisation.id == org_id))
        org = result.scalar_one_or_none()
        if not org:
            raise HTTPException(status_code=404, detail="Organisation not found")

        org.logo_url = logo_url
        await self.db.commit()
        await self.db.refresh(org)
        return org

    # ── Password reset ──────────────────────────────────────────────────────────

    async def forgot_password(self, data: ForgotPasswordRequest) -> str:
        result = await self.db.execute(select(User).where(User.email == data.email.lower(), User.is_active == True))
        user = result.scalar_one_or_none()

        # We return success even if user not found to prevent email enumeration
        if not user:
            return ""

        reset_token = secrets.token_urlsafe(32)
        user.password_reset_token = hash_token(reset_token)
        user.password_reset_expires_at = datetime.now(timezone.utc) + timedelta(hours=24)

        await self.db.commit()

        reset_url = f"{settings.frontend_url}/#/reset-password?token={reset_token}"

        from app.services.email_service import send_password_reset_email

        await send_password_reset_email(
            to=user.email,
            name=user.full_name,
            reset_url=reset_url,
        )
        return reset_url

    async def reset_password(self, data: ResetPasswordRequest) -> None:
        result = await self.db.execute(
            select(User).where(User.password_reset_token.in_(token_lookup_values(data.token)))
        )
        user = result.scalar_one_or_none()

        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invalid or expired reset token",
            )
        if user.password_reset_expires_at and user.password_reset_expires_at < datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="Reset token has expired",
            )

        user.hashed_password = hash_password(data.password)
        user.password_reset_token = None
        user.password_reset_expires_at = None
        user.token_version += 1  # revokes every other outstanding session
        await self.db.commit()

    # ── Get organisation ──────────────────────────────────────────────────

    async def get_organisation(self, org_id: uuid.UUID) -> Organisation:
        result = await self.db.execute(select(Organisation).where(Organisation.id == org_id))
        org = result.scalar_one_or_none()
        if not org:
            raise HTTPException(status_code=404, detail="Organisation not found")
        return org
