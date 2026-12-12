# backend/app/schemas/lead.py
import uuid
from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field, model_validator

from app.models.lead import LeadSource, LeadStage
from app.models.matter import MatterType

# ─── Requests ────────────────────────────────────────────────────────────────


class LeadCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    company: str | None = Field(None, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=50)
    source: LeadSource = LeadSource.other
    referred_by: str | None = Field(None, max_length=255)
    source_detail: str | None = Field(None, max_length=255)
    stage: LeadStage = LeadStage.new
    matter_type: MatterType | None = None
    notes: str | None = None
    assigned_to: uuid.UUID | None = None
    # Optional first follow-up, created alongside the lead.
    next_follow_up_on: date | None = None
    follow_up_note: str | None = Field(None, max_length=500)
    # Client-generated key so a retried request returns the original row
    # instead of creating a duplicate — see LeadService.create_lead.
    idempotency_key: str | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def _not_won_on_create(self):
        # Won is reached by converting the lead, which creates the client.
        if self.stage == LeadStage.won:
            raise ValueError("A new lead can't start as won. Convert it to a client instead.")
        return self


class LeadUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=255)
    company: str | None = Field(None, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=50)
    source: LeadSource | None = None
    referred_by: str | None = Field(None, max_length=255)
    source_detail: str | None = Field(None, max_length=255)
    stage: LeadStage | None = None
    lost_reason: str | None = Field(None, max_length=255)
    matter_type: MatterType | None = None
    notes: str | None = None
    assigned_to: uuid.UUID | None = None


class FollowUpCreate(BaseModel):
    due_on: date
    note: str = Field(..., min_length=1, max_length=500)


class FollowUpUpdate(BaseModel):
    due_on: date | None = None
    note: str | None = Field(None, min_length=1, max_length=500)
    completed: bool | None = None


class ConvertClientDetails(BaseModel):
    """Details for the new client. Any field left out is taken from the lead."""

    name: str | None = Field(None, min_length=2, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=50)
    address: str | None = Field(None, max_length=1000)
    client_type: str | None = Field(None, pattern="^(individual|corporate)$")


class ConvertMatterDetails(BaseModel):
    title: str | None = Field(None, min_length=2, max_length=255)
    matter_type: MatterType | None = None
    description: str | None = None
    assigned_to: uuid.UUID | None = None


class LeadConvertRequest(BaseModel):
    # Link to a client the firm already has, instead of creating one.
    existing_client_id: uuid.UUID | None = None
    client: ConvertClientDetails = ConvertClientDetails()
    matter: ConvertMatterDetails = ConvertMatterDetails()


# ─── Responses ───────────────────────────────────────────────────────────────


class FollowUpResponse(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    due_on: date
    note: str
    created_by: uuid.UUID | None
    completed_at: datetime | None
    completed_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class LeadResponse(BaseModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    name: str
    company: str | None
    email: str | None
    phone: str | None
    source: str
    referred_by: str | None
    source_detail: str | None
    stage: str
    lost_reason: str | None
    matter_type: str | None
    notes: str | None
    assigned_to: uuid.UUID | None
    assignee_name: str | None = None
    created_by: uuid.UUID | None
    next_follow_up_on: date | None
    client_id: uuid.UUID | None
    matter_id: uuid.UUID | None
    converted_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class LeadDetailResponse(LeadResponse):
    follow_ups: list[FollowUpResponse] = []


class DueFollowUpResponse(FollowUpResponse):
    lead_name: str
    lead_stage: str


class LeadSummaryResponse(BaseModel):
    """Counts for the Leads page header and pipeline columns."""

    by_stage: dict[str, int]
    by_source: dict[str, int]
    overdue_follow_ups: int
    due_today_follow_ups: int


class LeadConvertResponse(BaseModel):
    lead: LeadResponse
    client_id: uuid.UUID
    matter_id: uuid.UUID
    matter_reference_no: str
    client_created: bool
