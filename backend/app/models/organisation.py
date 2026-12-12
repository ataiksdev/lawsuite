import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # paystack
    paystack_customer_code: Mapped[str | None] = mapped_column(String(255), unique=True)
    paystack_subscription_code: Mapped[str | None] = mapped_column(String(255))
    # Required alongside paystack_subscription_code to call Paystack's
    # subscriptions.disable(code, token) API for in-app cancellation.
    paystack_subscription_email_token: Mapped[str | None] = mapped_column(String(255))
    plan: Mapped[str] = mapped_column(String(50), default="free", nullable=False)
    # "monthly" or "annually" for a paid plan, None on Free
    billing_interval: Mapped[str | None] = mapped_column(String(20))
    # End of the period covered by the last successful charge
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When set, the paid plan stops applying at this time (cancelled, or a
    # failed renewal's grace period); get_effective_plan treats it as Free after.
    plan_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why plan_expires_at is set: "cancelled" or "payment_failed"
    plan_expiry_reason: Mapped[str | None] = mapped_column(String(30))

    # Google Workspace integration
    google_access_token: Mapped[str | None] = mapped_column(Text)
    google_refresh_token: Mapped[str | None] = mapped_column(Text)
    google_token_expiry: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    google_scopes: Mapped[str | None] = mapped_column(Text)

    # Drive webhook channel (Phase 6)
    drive_webhook_channel_id: Mapped[str | None] = mapped_column(String(255))
    drive_webhook_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Random secret set on the watch channel at creation time; Google echoes
    # it back as X-Goog-Channel-Token on every notification, so webhooks.py
    # can verify a call actually came from Google and not a guessed channel_id.
    drive_webhook_token: Mapped[str | None] = mapped_column(String(255))

    # Trial and feature flags
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    feature_flags: Mapped[dict | list | None] = mapped_column(JSONB)

    # Invoicing — shown on the invoice header
    tin: Mapped[str | None] = mapped_column(String(50))
    vat_reg_no: Mapped[str | None] = mapped_column(String(50))
    # Bank transfer details printed in the invoice's "How to pay" block.
    # Clients pay by transfer; Lawmate does not collect invoice payments.
    bank_name: Mapped[str | None] = mapped_column(String(100))
    bank_account_name: Mapped[str | None] = mapped_column(String(255))
    bank_account_number: Mapped[str | None] = mapped_column(String(20))
    # Default terms printed at the foot of every invoice (free text).
    invoice_terms: Mapped[str | None] = mapped_column(Text)
    # Accent colour for the invoice letterhead, "#rrggbb". Null = Lawmate default.
    brand_color: Mapped[str | None] = mapped_column(String(7))

    # Branding — shown on the invoice/report letterhead, invite emails, and
    # in-app (sidebar, org switcher). logo_url points at a Supabase Storage
    # object (see LogoService); nullable everywhere, no default look.
    logo_url: Mapped[str | None] = mapped_column(String(500))
    # Optional full-width letterhead image; when set it replaces the
    # invoice's whole header band (see invoice.html).
    letterhead_url: Mapped[str | None] = mapped_column(String(500))
    # Pattern for new matter references. Tokens: {YYYY} (year), {YY}, and a
    # run of N in braces for the zero-padded sequence, e.g. {NNNN}.
    # None means the Lawmate default, MAT-{YYYY}-{NNNN}.
    matter_ref_pattern: Mapped[str | None] = mapped_column(String(50))
    # IANA time zone used to show court dates and reminders.
    timezone: Mapped[str | None] = mapped_column(String(64))
    address: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(String(50))
    website: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    members: Mapped[list["OrganisationMember"]] = relationship(
        back_populates="organisation", cascade="all, delete-orphan"
    )
    clients: Mapped[list["Client"]] = relationship(back_populates="organisation", cascade="all, delete-orphan")
    matters: Mapped[list["Matter"]] = relationship(back_populates="organisation", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<Organisation id={self.id} name={self.name}>"
