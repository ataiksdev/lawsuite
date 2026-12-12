# backend/app/api/leads.py
import math
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, status

from app.core.deps import AuthUser, MemberUser, ScopedDB
from app.models.lead import LeadSource, LeadStage
from app.schemas.lead import (
    DueFollowUpResponse,
    FollowUpCreate,
    FollowUpUpdate,
    LeadConvertRequest,
    LeadConvertResponse,
    LeadCreate,
    LeadDetailResponse,
    LeadSummaryResponse,
    LeadUpdate,
)
from app.services.billing_service import BillingService
from app.services.lead_service import LeadService


async def require_leads_plan(current_user: AuthUser, db: ScopedDB) -> None:
    """Leads is on Professional and higher (and during the free trial)."""
    await BillingService(db).check_feature_access(current_user.org_id, "leads")


router = APIRouter(dependencies=[Depends(require_leads_plan)])


@router.get("/", response_model=dict)
async def list_leads(
    current_user: AuthUser,
    db: ScopedDB,
    search: str | None = Query(None, description="Search name, company, email, phone or referrer"),
    stage: LeadStage | None = Query(None),
    source: LeadSource | None = Query(None),
    assigned_to: uuid.UUID | None = Query(None),
    include_closed: bool = Query(False, description="Include won and lost leads"),
    due: Literal["overdue", "today", "week"] | None = Query(None, description="Filter by next follow-up"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    """List the firm's leads. Open leads only unless include_closed or a stage is given."""
    service = LeadService(db)
    leads, total = await service.list_leads(
        org_id=current_user.org_id,
        search=search,
        stage=stage.value if stage else None,
        source=source.value if source else None,
        assigned_to=assigned_to,
        include_closed=include_closed,
        due=due,
        page=page,
        page_size=page_size,
    )
    return {
        "items": await service.to_responses(leads),
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": math.ceil(total / page_size) if total else 0,
    }


@router.get("/summary", response_model=LeadSummaryResponse)
async def lead_summary(current_user: AuthUser, db: ScopedDB):
    """Counts by stage and source, and how many follow-ups are overdue or due today."""
    return await LeadService(db).summary(current_user.org_id)


@router.get("/follow-ups/due", response_model=list[DueFollowUpResponse])
async def due_follow_ups(
    current_user: AuthUser,
    db: ScopedDB,
    within_days: int = Query(0, ge=0, le=60, description="Also include follow-ups due in the next N days"),
):
    """Open follow-ups that are overdue or due by today plus within_days."""
    return await LeadService(db).due_follow_ups(current_user.org_id, within_days)


@router.post("/", response_model=LeadDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_lead(payload: LeadCreate, current_user: MemberUser, db: ScopedDB):
    """Create a lead, with an optional first follow-up."""
    service = LeadService(db)
    lead = await service.create_lead(current_user.org_id, current_user.user_id, payload)
    return await service.to_detail(lead)


@router.get("/{lead_id}", response_model=LeadDetailResponse)
async def get_lead(lead_id: uuid.UUID, current_user: AuthUser, db: ScopedDB):
    service = LeadService(db)
    return await service.to_detail(await service.get_lead(lead_id, current_user.org_id))


@router.patch("/{lead_id}", response_model=LeadDetailResponse)
async def update_lead(lead_id: uuid.UUID, payload: LeadUpdate, current_user: MemberUser, db: ScopedDB):
    service = LeadService(db)
    return await service.to_detail(await service.update_lead(lead_id, current_user.org_id, payload))


@router.delete("/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lead(lead_id: uuid.UUID, current_user: MemberUser, db: ScopedDB):
    """Delete a lead and its follow-ups. A client made from it is kept."""
    await LeadService(db).delete_lead(lead_id, current_user.org_id, current_user.user_id)


@router.post("/{lead_id}/follow-ups", response_model=LeadDetailResponse, status_code=status.HTTP_201_CREATED)
async def add_follow_up(lead_id: uuid.UUID, payload: FollowUpCreate, current_user: MemberUser, db: ScopedDB):
    service = LeadService(db)
    lead = await service.add_follow_up(lead_id, current_user.org_id, current_user.user_id, payload)
    return await service.to_detail(lead)


@router.patch("/{lead_id}/follow-ups/{follow_up_id}", response_model=LeadDetailResponse)
async def update_follow_up(
    lead_id: uuid.UUID,
    follow_up_id: uuid.UUID,
    payload: FollowUpUpdate,
    current_user: MemberUser,
    db: ScopedDB,
):
    """Edit a follow-up's date or note, or tick it done (completed: true) or undo that."""
    service = LeadService(db)
    lead = await service.update_follow_up(lead_id, follow_up_id, current_user.org_id, current_user.user_id, payload)
    return await service.to_detail(lead)


@router.delete("/{lead_id}/follow-ups/{follow_up_id}", response_model=LeadDetailResponse)
async def delete_follow_up(lead_id: uuid.UUID, follow_up_id: uuid.UUID, current_user: MemberUser, db: ScopedDB):
    service = LeadService(db)
    return await service.to_detail(await service.delete_follow_up(lead_id, follow_up_id, current_user.org_id))


@router.post("/{lead_id}/convert", response_model=LeadConvertResponse)
async def convert_lead(lead_id: uuid.UUID, payload: LeadConvertRequest, current_user: MemberUser, db: ScopedDB):
    """
    Turn the lead into a client with an intake matter (or link an existing
    client) and mark it won. Fields left out are filled in from the lead.
    """
    return await LeadService(db).convert_lead(lead_id, current_user.org_id, current_user.user_id, payload)
