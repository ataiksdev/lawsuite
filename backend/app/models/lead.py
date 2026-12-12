"""
Leads: prospective clients a firm is still winning.

A lead is a person or company that has not yet instructed the firm. It
records where they came from (LinkedIn, WhatsApp, a referral, the website),
how far along the firm is with them (stage), and dated follow-ups that do
not need a matter, since a prospect has none yet. Converting a lead creates
the client and an intake matter and links them back here.

source, stage and matter_type are stored as plain strings (validated by the
schemas against the enums below) so a new source or stage needs no Postgres
enum migration.
"""

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class LeadSource(str, enum.Enum):
    linkedin = "linkedin"
    whatsapp = "whatsapp"
    referral = "referral"
    website = "website"
    other = "other"


class LeadStage(str, enum.Enum):
    new = "new"
    contacted = "contacted"
    consultation_booked = "consultation_booked"
    proposal_sent = "proposal_sent"
    won = "won"
    lost = "lost"


OPEN_LEAD_STAGES = (
    LeadStage.new,
    LeadStage.contacted,
    LeadStage.consultation_booked,
    LeadStage.proposal_sent,
)


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (UniqueConstraint("organisation_id", "idempotency_key", name="uq_leads_org_idempotency_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organisation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(100))

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    company: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(50))

    source: Mapped[str] = mapped_column(String(20), nullable=False, default=LeadSource.other.value, index=True)
    # Who referred them, when source is "referral".
    referred_by: Mapped[str | None] = mapped_column(String(255))
    # Free text about the source: the campaign, the website page, or what
    # "other" means for this lead.
    source_detail: Mapped[str | None] = mapped_column(String(255))

    stage: Mapped[str] = mapped_column(String(30), nullable=False, default=LeadStage.new.value, index=True)
    lost_reason: Mapped[str | None] = mapped_column(String(255))

    # The area of law they need, as a MatterType value. Pre-fills the intake
    # matter on conversion.
    matter_type: Mapped[str | None] = mapped_column(String(50))
    notes: Mapped[str | None] = mapped_column(Text)

    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    # Kept in step with the earliest open follow-up by LeadService, so lists
    # can sort and filter by it without a join. Never set directly by the API.
    next_follow_up_on: Mapped[date | None] = mapped_column(Date, index=True)

    # Set on conversion.
    client_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clients.id", ondelete="SET NULL"), index=True
    )
    matter_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("matters.id", ondelete="SET NULL")
    )
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    follow_ups: Mapped[list["LeadFollowUp"]] = relationship(
        back_populates="lead",
        cascade="all, delete-orphan",
        order_by="LeadFollowUp.due_on",
    )

    def __repr__(self) -> str:
        return f"<Lead id={self.id} name={self.name} stage={self.stage}>"


class LeadFollowUp(Base):
    """A dated next step on a lead (call back, send proposal). Needs no matter."""

    __tablename__ = "lead_follow_ups"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organisation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)

    due_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    note: Mapped[str] = mapped_column(String(500), nullable=False)

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    lead: Mapped["Lead"] = relationship(back_populates="follow_ups")

    def __repr__(self) -> str:
        return f"<LeadFollowUp id={self.id} lead={self.lead_id} due={self.due_on}>"
