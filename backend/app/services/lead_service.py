# backend/app/services/lead_service.py
"""
Leads: prospects a firm is still winning, with matter-less follow-ups and
conversion to a client plus an intake matter.

Every public method expects the caller to have checked the org's plan
includes Leads (see api/leads.py's router dependency).
"""

import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models.client import Client
from app.models.lead import OPEN_LEAD_STAGES, Lead, LeadFollowUp, LeadSource, LeadStage
from app.models.matter import MatterType
from app.models.organisation import Organisation
from app.models.user import OrganisationMember, User
from app.schemas.client import ClientCreate
from app.schemas.lead import (
    DueFollowUpResponse,
    FollowUpCreate,
    FollowUpResponse,
    FollowUpUpdate,
    LeadConvertRequest,
    LeadCreate,
    LeadDetailResponse,
    LeadResponse,
    LeadUpdate,
)
from app.schemas.matter import MatterCreate
from app.services.audit_log_service import AuditLogService

DEFAULT_TZ = "Africa/Lagos"

SOURCE_LABELS = {
    LeadSource.linkedin.value: "LinkedIn",
    LeadSource.whatsapp.value: "WhatsApp",
    LeadSource.referral.value: "referral",
    LeadSource.website.value: "website",
    LeadSource.other.value: "other",
}


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class LeadService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.audit = AuditLogService(db)

    # ── Helpers ─────────────────────────────────────────────────────────────

    async def org_today(self, org_id: uuid.UUID) -> date:
        """Today's date in the firm's time zone (Lagos when none is set)."""
        tz_name = (
            await self.db.execute(select(Organisation.timezone).where(Organisation.id == org_id))
        ).scalar_one_or_none() or DEFAULT_TZ
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            tz = ZoneInfo(DEFAULT_TZ)
        return datetime.now(tz).date()

    async def _verify_member(self, user_id: uuid.UUID, org_id: uuid.UUID) -> None:
        found = (
            await self.db.execute(
                select(OrganisationMember.user_id).where(
                    OrganisationMember.user_id == user_id,
                    OrganisationMember.organisation_id == org_id,
                )
            )
        ).scalar_one_or_none()
        if not found:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found in this organisation",
            )

    async def _assignee_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        if not user_ids:
            return {}
        rows = await self.db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids)))
        return {row.id: row.full_name for row in rows}

    async def to_response(self, lead: Lead) -> LeadResponse:
        return (await self.to_responses([lead]))[0]

    async def to_responses(self, leads: list[Lead]) -> list[LeadResponse]:
        names = await self._assignee_names({lead.assigned_to for lead in leads if lead.assigned_to})
        out = []
        for lead in leads:
            resp = LeadResponse.model_validate(lead)
            resp.assignee_name = names.get(lead.assigned_to) if lead.assigned_to else None
            out.append(resp)
        return out

    async def to_detail(self, lead: Lead) -> LeadDetailResponse:
        base = await self.to_response(lead)
        return LeadDetailResponse(
            **base.model_dump(),
            follow_ups=[FollowUpResponse.model_validate(f) for f in lead.follow_ups],
        )

    async def _refresh_next_follow_up(self, lead: Lead) -> None:
        """Set lead.next_follow_up_on to its earliest open follow-up's date."""
        lead.next_follow_up_on = (
            await self.db.execute(
                select(func.min(LeadFollowUp.due_on)).where(
                    LeadFollowUp.lead_id == lead.id,
                    LeadFollowUp.completed_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    # ── Reads ───────────────────────────────────────────────────────────────

    async def list_leads(
        self,
        org_id: uuid.UUID,
        search: str | None = None,
        stage: str | None = None,
        source: str | None = None,
        assigned_to: uuid.UUID | None = None,
        include_closed: bool = False,
        due: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[Lead], int]:
        query = select(Lead).where(Lead.organisation_id == org_id)

        if stage:
            query = query.where(Lead.stage == stage)
        elif not include_closed:
            query = query.where(Lead.stage.in_([s.value for s in OPEN_LEAD_STAGES]))
        if source:
            query = query.where(Lead.source == source)
        if assigned_to:
            query = query.where(Lead.assigned_to == assigned_to)
        if search:
            term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    Lead.name.ilike(term),
                    Lead.company.ilike(term),
                    Lead.email.ilike(term),
                    Lead.phone.ilike(term),
                    Lead.referred_by.ilike(term),
                )
            )
        if due:
            today = await self.org_today(org_id)
            if due == "overdue":
                query = query.where(Lead.next_follow_up_on < today)
            elif due == "today":
                query = query.where(Lead.next_follow_up_on == today)
            elif due == "week":
                query = query.where(Lead.next_follow_up_on <= today + timedelta(days=7))

        total = (await self.db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()

        query = (
            query.order_by(Lead.next_follow_up_on.asc().nulls_last(), Lead.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all()), total

    async def get_lead(self, lead_id: uuid.UUID, org_id: uuid.UUID) -> Lead:
        result = await self.db.execute(
            select(Lead)
            .where(Lead.id == lead_id, Lead.organisation_id == org_id)
            .options(selectinload(Lead.follow_ups))
            .execution_options(populate_existing=True)
        )
        lead = result.scalar_one_or_none()
        if not lead:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
        return lead

    async def summary(self, org_id: uuid.UUID) -> dict:
        stage_rows = await self.db.execute(
            select(Lead.stage, func.count()).where(Lead.organisation_id == org_id).group_by(Lead.stage)
        )
        by_stage = {s.value: 0 for s in LeadStage}
        by_stage.update({row[0]: row[1] for row in stage_rows})

        source_rows = await self.db.execute(
            select(Lead.source, func.count())
            .where(
                Lead.organisation_id == org_id,
                Lead.stage.in_([s.value for s in OPEN_LEAD_STAGES]),
            )
            .group_by(Lead.source)
        )
        by_source = {s.value: 0 for s in LeadSource}
        by_source.update({row[0]: row[1] for row in source_rows})

        today = await self.org_today(org_id)
        open_follow_up = and_(
            LeadFollowUp.organisation_id == org_id,
            LeadFollowUp.completed_at.is_(None),
        )
        overdue = (
            await self.db.execute(
                select(func.count()).select_from(LeadFollowUp).where(open_follow_up, LeadFollowUp.due_on < today)
            )
        ).scalar_one()
        due_today = (
            await self.db.execute(
                select(func.count()).select_from(LeadFollowUp).where(open_follow_up, LeadFollowUp.due_on == today)
            )
        ).scalar_one()

        return {
            "by_stage": by_stage,
            "by_source": by_source,
            "overdue_follow_ups": overdue,
            "due_today_follow_ups": due_today,
        }

    async def due_follow_ups(self, org_id: uuid.UUID, within_days: int = 0) -> list[DueFollowUpResponse]:
        """Open follow-ups due on or before today + within_days, oldest first."""
        today = await self.org_today(org_id)
        rows = await self.db.execute(
            select(LeadFollowUp, Lead.name, Lead.stage)
            .join(Lead, Lead.id == LeadFollowUp.lead_id)
            .where(
                LeadFollowUp.organisation_id == org_id,
                LeadFollowUp.completed_at.is_(None),
                LeadFollowUp.due_on <= today + timedelta(days=within_days),
            )
            .order_by(LeadFollowUp.due_on.asc(), LeadFollowUp.created_at.asc())
            .limit(200)
        )
        return [
            DueFollowUpResponse(
                **FollowUpResponse.model_validate(fu).model_dump(),
                lead_name=name,
                lead_stage=stage,
            )
            for fu, name, stage in rows
        ]

    # ── Lead writes ─────────────────────────────────────────────────────────

    async def _get_by_idempotency_key(self, org_id: uuid.UUID, key: str) -> Lead | None:
        result = await self.db.execute(select(Lead).where(Lead.organisation_id == org_id, Lead.idempotency_key == key))
        return result.scalar_one_or_none()

    async def create_lead(self, org_id: uuid.UUID, user_id: uuid.UUID, data: LeadCreate) -> Lead:
        if data.idempotency_key:
            existing = await self._get_by_idempotency_key(org_id, data.idempotency_key)
            if existing:
                return await self.get_lead(existing.id, org_id)

        if data.assigned_to:
            await self._verify_member(data.assigned_to, org_id)

        lead = Lead(
            organisation_id=org_id,
            idempotency_key=data.idempotency_key,
            name=data.name.strip(),
            company=_clean(data.company),
            email=data.email.lower() if data.email else None,
            phone=_clean(data.phone),
            source=data.source.value,
            referred_by=_clean(data.referred_by),
            source_detail=_clean(data.source_detail),
            stage=data.stage.value,
            matter_type=data.matter_type.value if data.matter_type else None,
            notes=data.notes,
            assigned_to=data.assigned_to,
            created_by=user_id,
            next_follow_up_on=data.next_follow_up_on,
        )
        self.db.add(lead)
        await self.db.flush()

        if data.next_follow_up_on:
            self.db.add(
                LeadFollowUp(
                    lead_id=lead.id,
                    organisation_id=org_id,
                    due_on=data.next_follow_up_on,
                    note=_clean(data.follow_up_note) or "Follow up",
                    created_by=user_id,
                )
            )

        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            if data.idempotency_key:
                existing = await self._get_by_idempotency_key(org_id, data.idempotency_key)
                if existing:
                    return await self.get_lead(existing.id, org_id)
            raise
        return await self.get_lead(lead.id, org_id)

    async def update_lead(self, lead_id: uuid.UUID, org_id: uuid.UUID, data: LeadUpdate) -> Lead:
        lead = await self.get_lead(lead_id, org_id)
        update_data = data.model_dump(exclude_unset=True)

        new_stage = update_data.get("stage")
        if new_stage is not None:
            new_stage = LeadStage(new_stage).value
            if lead.converted_at and new_stage != lead.stage:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This lead is already a client, so its stage can't change.",
                )
            if new_stage == LeadStage.won.value and not lead.converted_at:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Convert the lead to a client to mark it won.",
                )

        if update_data.get("assigned_to"):
            await self._verify_member(update_data["assigned_to"], org_id)

        for field, value in update_data.items():
            if field in ("name", "source", "stage") and value is None:
                # Required columns: an explicit null means "leave as is".
                continue
            if field == "name" and value:
                value = value.strip()
            elif field == "email" and value:
                value = value.lower()
            elif field in ("source", "stage", "matter_type") and value is not None:
                value = value.value if hasattr(value, "value") else value
            elif field in ("company", "phone", "referred_by", "source_detail", "lost_reason"):
                value = _clean(value)
            setattr(lead, field, value)

        if lead.stage != LeadStage.lost.value:
            lead.lost_reason = None

        await self.db.commit()
        return await self.get_lead(lead.id, org_id)

    async def delete_lead(self, lead_id: uuid.UUID, org_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        """Delete a lead and its follow-ups. A client made from it is kept."""
        lead = await self.get_lead(lead_id, org_id)
        await self.audit.log(
            org_id=org_id,
            actor_id=actor_id,
            action="lead.deleted",
            entity_type="lead",
            entity_id=lead.id,
            summary=f"Deleted lead '{lead.name}'",
        )
        await self.db.delete(lead)
        await self.db.commit()

    # ── Follow-ups ──────────────────────────────────────────────────────────

    async def _get_follow_up(self, lead: Lead, follow_up_id: uuid.UUID) -> LeadFollowUp:
        for fu in lead.follow_ups:
            if fu.id == follow_up_id:
                return fu
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Follow-up not found")

    async def add_follow_up(
        self, lead_id: uuid.UUID, org_id: uuid.UUID, user_id: uuid.UUID, data: FollowUpCreate
    ) -> Lead:
        lead = await self.get_lead(lead_id, org_id)
        self.db.add(
            LeadFollowUp(
                lead_id=lead.id,
                organisation_id=org_id,
                due_on=data.due_on,
                note=data.note.strip(),
                created_by=user_id,
            )
        )
        await self.db.flush()
        await self._refresh_next_follow_up(lead)
        await self.db.commit()
        return await self.get_lead(lead.id, org_id)

    async def update_follow_up(
        self,
        lead_id: uuid.UUID,
        follow_up_id: uuid.UUID,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        data: FollowUpUpdate,
    ) -> Lead:
        lead = await self.get_lead(lead_id, org_id)
        fu = await self._get_follow_up(lead, follow_up_id)
        if data.due_on is not None:
            fu.due_on = data.due_on
        if data.note is not None:
            fu.note = data.note.strip()
        if data.completed is True and fu.completed_at is None:
            fu.completed_at = datetime.now(timezone.utc)
            fu.completed_by = user_id
        elif data.completed is False:
            fu.completed_at = None
            fu.completed_by = None
        await self.db.flush()
        await self._refresh_next_follow_up(lead)
        await self.db.commit()
        return await self.get_lead(lead.id, org_id)

    async def delete_follow_up(self, lead_id: uuid.UUID, follow_up_id: uuid.UUID, org_id: uuid.UUID) -> Lead:
        lead = await self.get_lead(lead_id, org_id)
        fu = await self._get_follow_up(lead, follow_up_id)
        await self.db.delete(fu)
        await self.db.flush()
        await self._refresh_next_follow_up(lead)
        await self.db.commit()
        return await self.get_lead(lead.id, org_id)

    # ── Conversion ──────────────────────────────────────────────────────────

    def _conversion_notes(self, lead: Lead) -> str:
        parts = [f"Converted from a lead. Source: {SOURCE_LABELS.get(lead.source, lead.source)}"]
        if lead.referred_by:
            parts[0] += f", referred by {lead.referred_by}"
        if lead.source_detail:
            parts[0] += f" ({lead.source_detail})"
        parts[0] += "."
        if lead.company:
            parts.append(f"Contact person: {lead.name}.")
        if lead.notes:
            parts.append(lead.notes)
        return "\n".join(parts)

    async def convert_lead(
        self,
        lead_id: uuid.UUID,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        data: LeadConvertRequest,
    ) -> dict:
        """
        Create the client (or link an existing one) and an intake matter,
        then mark the lead won. Both creates carry an idempotency key built
        from the lead id, so a retried request can't make a second client or
        matter. If the matter can't be created, a client made by this call
        is removed again, so the lead stays as it was.
        """
        from app.services.billing_service import BillingService
        from app.services.client_service import ClientService
        from app.services.matter_service import MatterService

        lead = await self.get_lead(lead_id, org_id)
        if lead.converted_at:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This lead has already been converted to a client.",
            )
        if lead.stage == LeadStage.lost.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This lead is marked lost. Move it back to an open stage before converting it.",
            )

        client_service = ClientService(self.db)
        if data.existing_client_id:
            client = await client_service.get_client(data.existing_client_id, org_id)
            if not client.is_active:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="That client is archived. Pick an active client or create a new one.",
                )

        matter_assignee = data.matter.assigned_to or lead.assigned_to
        if data.matter.assigned_to:
            await self._verify_member(data.matter.assigned_to, org_id)

        # Fail before creating anything if the plan's matter limit is reached.
        await BillingService(self.db).check_matter_limit(org_id)
        await self.db.commit()  # release the org row lock check_matter_limit takes

        key = f"lead-convert-{lead.id}"
        client_created = False
        if data.existing_client_id:
            client_id = data.existing_client_id
        else:
            details = data.client
            default_name = lead.company or lead.name
            client = await client_service.create_client(
                org_id=org_id,
                data=ClientCreate(
                    name=details.name or default_name,
                    email=details.email or lead.email,
                    phone=details.phone or lead.phone,
                    address=details.address,
                    notes=self._conversion_notes(lead),
                    client_type=details.client_type or ("corporate" if lead.company else "individual"),
                    idempotency_key=key,
                ),
            )
            client_id = client.id
            client_created = True

        matter_type = data.matter.matter_type or (MatterType(lead.matter_type) if lead.matter_type else None)
        try:
            matter = await MatterService(self.db).create_matter(
                org_id=org_id,
                user_id=user_id,
                data=MatterCreate(
                    client_id=client_id,
                    title=data.matter.title or f"Intake: {lead.company or lead.name}",
                    matter_type=matter_type or MatterType.advisory,
                    description=data.matter.description,
                    assigned_to=matter_assignee,
                    idempotency_key=key,
                ),
            )
        except Exception:
            await self.db.rollback()
            if client_created:
                orphan = await self.db.get(Client, client_id)
                if orphan is not None:
                    await self.db.delete(orphan)
                    await self.db.commit()
            raise

        lead = await self.get_lead(lead.id, org_id)
        lead.client_id = client_id
        lead.matter_id = matter.id
        lead.stage = LeadStage.won.value
        lead.lost_reason = None
        lead.converted_at = datetime.now(timezone.utc)
        await self.audit.log(
            org_id=org_id,
            actor_id=user_id,
            action="lead.converted",
            entity_type="lead",
            entity_id=lead.id,
            summary=f"Converted lead '{lead.name}' to a client with matter {matter.reference_no}",
            metadata={"client_id": str(client_id), "matter_id": str(matter.id)},
        )
        await self.db.commit()
        lead = await self.get_lead(lead.id, org_id)
        return {
            "lead": await self.to_response(lead),
            "client_id": client_id,
            "matter_id": matter.id,
            "matter_reference_no": matter.reference_no,
            "client_created": client_created,
        }
