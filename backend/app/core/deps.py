# backend/app/core/deps.py
import uuid
from typing import Annotated, Optional

from fastapi import Depends, HTTPException, Query, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.oauth2.credentials import Credentials
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import decode_token

security = HTTPBearer(auto_error=False)


class CurrentUser:
    def __init__(self, user_id: uuid.UUID, org_id: uuid.UUID, role: str):
        self.user_id = user_id
        self.org_id = org_id
        self.role = role

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_member(self) -> bool:
        return self.role in ("admin", "member")


_ROLE_RANK = {"viewer": 0, "member": 1, "admin": 2}


def _decode_access_token(raw_token: str) -> tuple[uuid.UUID, uuid.UUID, str, int]:
    """Validate the JWT itself: signature, expiry, type and required claims."""
    try:
        payload = decode_token(raw_token)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is not an access token",
        )

    user_id = payload.get("sub")
    org_id = payload.get("org_id")
    if not user_id or not org_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing required claims",
        )
    return uuid.UUID(user_id), uuid.UUID(org_id), payload.get("role", "member"), int(payload.get("tv", 0))


async def _verify_session(
    db: AsyncSession, user_id: uuid.UUID, org_id: uuid.UUID, token_role: str, token_version: int
) -> str:
    """
    Check the token against the database on every request, so that a
    password reset, "sign out everywhere", deactivation or removal from the
    firm takes effect at once rather than when the access token expires.
    Returns the effective role: the lower of the token's role and the
    member's current role, so a demotion also applies immediately.
    """
    from app.models.organisation import Organisation
    from app.models.user import OrganisationMember, User

    row = (
        await db.execute(
            select(User.token_version, User.is_active, OrganisationMember.role, Organisation.is_active)
            .join(OrganisationMember, OrganisationMember.user_id == User.id)
            .join(Organisation, Organisation.id == OrganisationMember.organisation_id)
            .where(User.id == user_id, OrganisationMember.organisation_id == org_id)
        )
    ).first()

    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is no longer valid")
    current_version, user_active, member_role, org_active = row
    if not user_active or current_version != token_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is no longer valid")
    if not org_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This organisation has been deactivated")

    db_role = member_role.value if hasattr(member_role, "value") else str(member_role)
    return min(token_role, db_role, key=lambda r: _ROLE_RANK.get(r, 0))


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    user_id, org_id, token_role, token_version = _decode_access_token(credentials.credentials)
    role = await _verify_session(db, user_id, org_id, token_role, token_version)
    return CurrentUser(user_id=user_id, org_id=org_id, role=role)


async def get_current_user_sse(
    ticket: Optional[str] = Query(None),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
) -> CurrentUser:
    """
    Auth for the SSE stream only. EventSource can't send an Authorization
    header, so the browser passes a short-lived single-use ?ticket= (minted
    via POST /notifications/stream-ticket) instead of a raw JWT — see
    app/services/stream_ticket_service.py. Falls back to a normal bearer
    token for non-browser callers (tests, tooling).
    """
    from app.services.stream_ticket_service import consume_ticket

    if ticket:
        resolved = await consume_ticket(ticket)
        if not resolved:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired stream ticket",
            )
        return CurrentUser(
            user_id=uuid.UUID(resolved["user_id"]),
            org_id=uuid.UUID(resolved["org_id"]),
            role=resolved["role"],
        )

    # Bearer fallback for non-browser callers. The stream holds no DB
    # connection while open (see notifications.notification_stream), so the
    # session check uses its own short-lived session here.
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    from app.core.database import AsyncSessionLocal, _reset_rls_bypass

    user_id, org_id, token_role, token_version = _decode_access_token(credentials.credentials)
    async with AsyncSessionLocal() as session:
        await _reset_rls_bypass(session)
        role = await _verify_session(session, user_id, org_id, token_role, token_version)
    return CurrentUser(user_id=user_id, org_id=org_id, role=role)


def require_admin(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


def require_member(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """
    Gate for any endpoint that creates/edits/deletes data. Viewers get
    read-only access -- listing/reading (AuthUser) is unaffected.
    """
    if not current_user.is_member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Viewers have read-only access. Ask an admin to change your role to make changes.",
        )
    return current_user


async def get_scoped_db(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AsyncSession:
    """
    Tenant-scoped session for routes that operate on a single org's data
    (matters, clients, tasks, documents). Narrows the RLS context set by
    get_db from "bypass" to "this org only" -- a service query that forgets
    an organisation_id filter now returns nothing instead of another
    tenant's rows. Do NOT use this for platform-admin, webhook, or
    cross-org routes.
    """
    await db.execute(text("SELECT set_config('app.bypass_rls', 'off', false)"))
    await db.execute(
        text("SELECT set_config('app.current_org_id', :org_id, false)"),
        {"org_id": str(current_user.org_id)},
    )
    return db


async def get_google_credentials(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Credentials:
    """
    Dependency that returns valid Google credentials for the current org.
    Raises 400 if Google Workspace is not connected.
    Auto-refreshes the access token if it is expired.
    Used by Drive, Docs, Gmail, and Calendar connectors.
    """
    from app.services.google_auth_service import GoogleAuthService

    service = GoogleAuthService(db)
    return await service.get_valid_credentials(current_user.org_id)


# ─── Annotated shorthands for route signatures ────────────────────────────────

AuthUser = Annotated[CurrentUser, Depends(get_current_user)]
SSEUser = Annotated[CurrentUser, Depends(get_current_user_sse)]
AdminUser = Annotated[CurrentUser, Depends(require_admin)]
MemberUser = Annotated[CurrentUser, Depends(require_member)]
DB = Annotated[AsyncSession, Depends(get_db)]
ScopedDB = Annotated[AsyncSession, Depends(get_scoped_db)]
GoogleCreds = Annotated[Credentials, Depends(get_google_credentials)]
