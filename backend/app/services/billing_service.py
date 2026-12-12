# backend/app/services/billing_service.py
import hashlib
import hmac
import logging
import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.billing_transaction import BillingTransaction
from app.models.organisation import Organisation
from app.services import email_service
from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)

# ── Plan catalogue ────────────────────────────────────────────────────────────
#
# The single source of truth for what each plan costs and allows. Amounts are
# in kobo (NGN x 100) and MUST equal the amount of the matching Paystack plan.
# frontend/src/lib/plans.json mirrors the display side of this catalogue, and
# tests/test_billing.py fails if the two drift apart.
#
# Internal keys are kept stable for existing data and webhooks:
#   "solo"   is sold as Solo
#   "pro"    is sold as Professional
#   "firm"   is sold as Firm
#   "agency" is sold as Chambers

BillingInterval = Literal["monthly", "annually"]
PaidPlan = Literal["solo", "pro", "firm", "agency"]
PAID_PLANS: tuple[str, ...] = ("solo", "pro", "firm", "agency")
INTERVALS: tuple[str, ...] = ("monthly", "annually")

PLAN_FEATURES = {
    "free": {
        "name": "Free",
        "plan_code": "",
        "amount_kobo": 0,
        "prices_kobo": {"monthly": 0, "annually": 0},
        "max_matters": 5,
        "max_seats": 1,
        "drive_integration": False,
        "reports": False,
        "advanced_tasks": False,
        "api_access": False,
        "leads": False,
    },
    "solo": {
        "name": "Solo",
        "plan_code": "",
        "amount_kobo": 500_000,  # ₦5,000 / month
        "prices_kobo": {"monthly": 500_000, "annually": 5_000_000},  # ₦50,000 / year
        "max_matters": 20,
        "max_seats": 1,
        "drive_integration": True,
        "reports": True,
        "mfa": True,
        "advanced_tasks": False,
        "api_access": False,
        "leads": False,
    },
    "pro": {
        "name": "Professional",
        "plan_code": "",
        "amount_kobo": 1_500_000,  # ₦15,000 / month
        "prices_kobo": {"monthly": 1_500_000, "annually": 15_000_000},  # ₦150,000 / year
        "max_matters": None,
        "max_seats": 3,
        "drive_integration": True,
        "reports": True,
        "mfa": True,
        "advanced_tasks": False,
        "api_access": False,
        "leads": True,
    },
    "firm": {
        "name": "Firm",
        "plan_code": "",
        "amount_kobo": 4_000_000,  # ₦40,000 / month
        "prices_kobo": {"monthly": 4_000_000, "annually": 40_000_000},  # ₦400,000 / year
        "max_matters": None,
        "max_seats": 10,
        "drive_integration": True,
        "reports": True,
        "mfa": True,
        "advanced_tasks": True,
        "api_access": False,
        "leads": True,
    },
    "agency": {
        "name": "Chambers",
        "plan_code": "",
        "amount_kobo": 7_500_000,  # ₦75,000 / month
        "prices_kobo": {"monthly": 7_500_000, "annually": 75_000_000},  # ₦750,000 / year
        "max_matters": None,
        "max_seats": 25,
        "drive_integration": True,
        "reports": True,
        "mfa": True,
        "advanced_tasks": True,
        "api_access": True,
        "leads": True,
    },
    "trial": {
        "name": "Free Trial",
        "plan_code": "",
        "amount_kobo": 0,
        "prices_kobo": {"monthly": 0, "annually": 0},
        "max_matters": None,  # full access during trial
        "max_seats": 5,
        "drive_integration": True,
        "reports": True,
        "mfa": True,
        "advanced_tasks": True,
        "api_access": False,
        "leads": True,
    },
}

# Keys that describe pricing rather than features; stripped from feature dicts.
NON_FEATURE_KEYS = ("name", "plan_code", "amount_kobo", "prices_kobo", "plan_codes")


def plan_code_for(plan: str, interval: str) -> str:
    """The Paystack plan code configured for a paid plan and interval ("" if unset)."""
    codes = {
        ("solo", "monthly"): settings.paystack_solo_plan_code,
        ("solo", "annually"): settings.paystack_solo_annual_plan_code,
        ("pro", "monthly"): settings.paystack_pro_plan_code,
        ("pro", "annually"): settings.paystack_pro_annual_plan_code,
        ("firm", "monthly"): settings.paystack_firm_plan_code,
        ("firm", "annually"): settings.paystack_firm_annual_plan_code,
        ("agency", "monthly"): settings.paystack_agency_plan_code,
        ("agency", "annually"): settings.paystack_agency_annual_plan_code,
    }
    return codes.get((plan, interval), "") or ""


def plan_for_code(plan_code: str | None) -> tuple[str, str] | None:
    """Map a Paystack plan code back to (plan, interval), or None if unknown."""
    if not plan_code:
        return None
    for plan in PAID_PLANS:
        for interval in INTERVALS:
            if plan_code_for(plan, interval) == plan_code:
                return plan, interval
    return None


def price_kobo(plan: str, interval: str) -> int:
    return PLAN_FEATURES[plan]["prices_kobo"][interval]


def period_end_after(start: datetime, interval: str | None) -> datetime:
    """End of a billing period that starts at `start`."""
    if interval == "annually":
        try:
            return start.replace(year=start.year + 1)
        except ValueError:  # 29 Feb
            return start.replace(year=start.year + 1, day=28)
    month = start.month + 1
    year = start.year + (1 if month > 12 else 0)
    month = 1 if month > 12 else month
    day = start.day
    while True:
        try:
            return start.replace(year=year, month=month, day=day)
        except ValueError:
            day -= 1


def _load_plan_codes() -> None:
    """Expose the monthly plan code on each paid plan for older callers."""
    for plan in PAID_PLANS:
        PLAN_FEATURES[plan]["plan_code"] = plan_code_for(plan, "monthly")


_load_plan_codes()

# ── Webhook verification ──────────────────────────────────────────────────────


def verify_paystack_signature(payload: bytes, signature: str) -> bool:
    """
    Verify a Paystack webhook signature.

    Paystack signs webhook payloads using HMAC SHA512 with the secret key.
    The signature is sent in the x-paystack-signature header.
    We must verify this before processing any webhook event.

    See: https://paystack.com/docs/payments/webhooks/
    """
    computed = hmac.new(
        key=settings.paystack_secret_key.encode("utf-8"),
        msg=payload,
        digestmod=hashlib.sha512,
    ).hexdigest()
    # Use hmac.compare_digest for constant-time comparison (prevents timing attacks)
    return hmac.compare_digest(computed, signature)


# ── Effective plan resolution ─────────────────────────────────────────────────


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def plan_has_expired(org: Organisation, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    expires = _aware(org.plan_expires_at)
    return bool(expires and expires <= now and org.plan != "free")


def get_effective_plan(org: Organisation) -> tuple[str, dict]:
    """
    Determine what plan features the org actually gets right now.

    Resolution order (highest priority first):
      1. Per-org feature_flags overrides (set by platform admin)
      2. Active trial (trial_ends_at > now and trial_used is False)
      3. Paid plan

    Returns (effective_plan_name, features_dict).
    The features_dict has all feature keys with their resolved values.
    """
    now = datetime.now(timezone.utc)

    # Determine base plan
    if org.trial_ends_at and org.trial_ends_at.replace(tzinfo=timezone.utc) > now and not org.trial_used:
        plan_name = "trial"
    elif plan_has_expired(org, now):
        # Cancelled, or a failed renewal's grace period has run out
        plan_name = "free"
    else:
        plan_name = org.plan

    # Start from plan defaults
    features = dict(PLAN_FEATURES.get(plan_name, PLAN_FEATURES["free"]))

    # Apply per-org overrides (platform admin can set individual flags)
    if org.feature_flags:
        for key, value in org.feature_flags.items():
            if key in features:
                features[key] = value

    return plan_name, features


def _read_value(source: Any, *path: str) -> Any:
    """
    Read nested values from either SDK objects or plain dicts.
    Paystack SDK responses can expose attributes while tests often use dicts/mocks.
    """
    value = source
    for key in path:
        if value is None:
            return None
        if isinstance(value, dict):
            value = value.get(key)
        else:
            value = getattr(value, key, None)
    return value


def _split_full_name(name: str) -> tuple[str | None, str | None]:
    """
    Paystack's customer API expects first_name/last_name, not full_name.
    """
    parts = [part for part in name.strip().split() if part]
    if not parts:
        return None, None
    if len(parts) == 1:
        return parts[0], None
    return parts[0], " ".join(parts[1:])


def _metadata_dict(source: Any) -> dict:
    """Paystack sends metadata as a dict, a JSON string, or not at all."""
    if isinstance(source, dict):
        return source
    if isinstance(source, str) and source:
        import json

        try:
            value = json.loads(source)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}
    return {}


def _parse_paid_at(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return _aware(raw)
    if not raw or not isinstance(raw, str):
        return None
    try:
        return _aware(datetime.fromisoformat(raw.replace("Z", "+00:00")))
    except ValueError:
        return None


def _plan_label(org: Organisation) -> str:
    effective, _ = get_effective_plan(org)
    return PLAN_FEATURES.get(effective, PLAN_FEATURES["free"])["name"]


def _date_label(value: datetime) -> str:
    return f"{value.day} {value.strftime('%B %Y')}"


async def _email_org_admins(db: AsyncSession, org: Organisation, send) -> None:
    """Email every admin of an org; one failed send never blocks the rest."""
    from app.models.user import OrganisationMember, User, UserRole

    admins = (
        (
            await db.execute(
                select(User)
                .join(OrganisationMember, OrganisationMember.user_id == User.id)
                .where(
                    OrganisationMember.organisation_id == org.id,
                    OrganisationMember.role == UserRole.admin,
                    User.is_active == True,  # noqa: E712
                )
            )
        )
        .scalars()
        .all()
    )
    for admin in admins:
        try:
            await send(admin)
        except Exception as exc:  # pragma: no cover - logged, never raised
            print(f"[BILLING EMAIL ERROR] {exc}")


class BillingService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.notifications = NotificationService(db)

    async def _get_org(self, org_id: uuid.UUID, for_update: bool = False) -> Organisation:
        query = select(Organisation).where(Organisation.id == org_id)
        if for_update:
            # Serializes concurrent limit checks for the same org: the second
            # request's lock acquisition blocks until the first commits (or
            # rolls back), so its count query sees the first request's
            # already-committed insert instead of racing it.
            query = query.with_for_update()
        result = await self.db.execute(query)
        org = result.scalar_one_or_none()
        if not org:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Organisation not found",
            )
        return org

    # ── Paystack customer ─────────────────────────────────────────────────

    async def get_or_create_customer(self, org_id: uuid.UUID, email: str, name: str) -> str:
        """
        Get or create a Paystack customer for this organisation.
        Returns the Paystack customer_code (e.g. CUS_xxxxxxxxxx).
        Stored on the org so we don't create duplicates.
        """
        from pypaystack2 import AsyncPaystackClient

        org = await self._get_org(org_id)
        if org.paystack_customer_code:
            return org.paystack_customer_code

        first_name, last_name = _split_full_name(name)
        client = AsyncPaystackClient(secret_key=settings.paystack_secret_key)
        response = await client.customers.create(
            email=email,
            first_name=first_name,
            last_name=last_name,
        )

        if not response.status:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Paystack customer creation failed: {response.message}",
            )

        org.paystack_customer_code = response.data.customer_code
        await self.db.commit()
        return response.data.customer_code

    # ── Initialise transaction / subscription ─────────────────────────────

    async def initialize_subscription(
        self,
        org_id: uuid.UUID,
        plan: str,
        callback_url: str,
        user_email: str,
        interval: str = "monthly",
    ) -> dict:
        """
        Initialise a Paystack subscription for an organisation.

        Returns {"authorization_url": ..., "reference": ...}
        Frontend redirects the user to authorization_url to complete payment.
        After payment Paystack calls our webhook and we activate the plan.
        """
        from pypaystack2 import AsyncPaystackClient

        if plan not in PAID_PLANS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid plan: {plan}. Choose one of: {', '.join(PAID_PLANS)}.",
            )
        if interval not in INTERVALS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid billing interval: {interval}. Choose 'monthly' or 'annually'.",
            )

        plan_code = plan_code_for(plan, interval)
        if not plan_code:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    f"{PLAN_FEATURES[plan]['name']} ({interval}) billing is not set up yet. " "Please contact support."
                ),
            )

        amount_kobo = price_kobo(plan, interval)
        metadata = {
            "org_id": str(org_id),
            "plan": plan,
            "interval": interval,
            "cancel_action": f"{settings.frontend_url}/#/admin/billing?paystack=cancelled",
        }
        init_kwargs: dict[str, Any] = {"plan": plan_code}

        # Paying during the free trial: the first payment covers the period that
        # starts when the trial ends, so no trial days are lost. Paystack starts
        # a plan subscription on the day of payment, so instead we take a one-off
        # card payment now and, once it succeeds, create the subscription with
        # its first debit one period after the trial ends (see _start_after_trial).
        org = await self._get_org(org_id)
        trial_ends = _aware(org.trial_ends_at)
        if trial_ends and trial_ends > datetime.now(timezone.utc) and not org.trial_used:
            from pypaystack2.enums import Channel

            metadata["starts_at"] = trial_ends.isoformat()
            init_kwargs = {"channels": [Channel.CARD]}  # a reusable card authorisation for renewals

        client = AsyncPaystackClient(secret_key=settings.paystack_secret_key)
        response = await client.transactions.initialize(
            amount=amount_kobo,
            email=user_email,
            callback_url=callback_url,
            metadata=metadata,
            **init_kwargs,
        )

        if not response.status:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Paystack initialisation failed: {response.message}",
            )

        return {
            "authorization_url": response.data.authorization_url,
            "reference": response.data.reference,
            "access_code": response.data.access_code,
            "amount_kobo": amount_kobo,
            "interval": interval,
            "starts_at": metadata.get("starts_at"),
        }

    async def _start_after_trial(
        self,
        org: Organisation,
        plan: str,
        interval: str,
        starts_at: datetime,
        authorization_code: str | None,
        customer: str | None,
        create_subscription: bool,
    ) -> None:
        """
        Book a paid plan that begins when the trial ends.

        The trial stays active (trial_used is left alone), so the firm keeps
        every trial feature until then. The payment just taken covers
        [starts_at, starts_at + interval); Paystack's subscription is created
        with its first debit at the end of that period. Only the caller that
        recorded the payment first creates the subscription, so the verify
        call and the charge.success webhook can't both create one.
        """
        org.plan = plan
        org.billing_interval = interval
        org.plan_expires_at = None
        org.plan_expiry_reason = None
        org.current_period_end = period_end_after(starts_at, interval)
        if not create_subscription:
            return

        from pypaystack2 import AsyncPaystackClient

        plan_code = plan_code_for(plan, interval)
        if not (plan_code and customer):
            logger.error("trial checkout for org %s: cannot create subscription (plan_code/customer missing)", org.id)
            return
        try:
            client = AsyncPaystackClient(secret_key=settings.paystack_secret_key)
            response = await client.subscriptions.create(
                customer=customer,
                plan=plan_code,
                authorization=authorization_code,
                start_date=org.current_period_end.isoformat(),
            )
            if not response.status:
                logger.error("trial checkout for org %s: subscription create failed: %s", org.id, response.message)
                return
            raw = getattr(response, "raw", None)
            data = raw.get("data") if isinstance(raw, dict) and raw.get("data") else response.data
            code = _read_value(data, "subscription_code")
            token = _read_value(data, "email_token")
            if code:
                org.paystack_subscription_code = code
            if token:
                org.paystack_subscription_email_token = token
            logger.info("trial checkout for org %s: subscription %s starts %s", org.id, code, org.current_period_end)
        except Exception:
            logger.exception("trial checkout for org %s: subscription create raised", org.id)

    def _activate_plan(
        self,
        org: Organisation,
        plan: str,
        interval: str | None,
        paid_at: datetime | None = None,
    ) -> None:
        """Put an org on a paid plan after a successful charge."""
        org.plan = plan
        org.trial_used = True
        if interval:
            org.billing_interval = interval
        org.plan_expires_at = None
        org.plan_expiry_reason = None
        if paid_at is not None:
            org.current_period_end = period_end_after(paid_at, interval or org.billing_interval)

    def _downgrade_to_free(self, org: Organisation) -> None:
        org.plan = "free"
        org.billing_interval = None
        org.plan_expires_at = None
        org.plan_expiry_reason = None
        org.paystack_subscription_code = None
        org.paystack_subscription_email_token = None

    async def _org_by_customer(self, event_data: dict) -> Organisation | None:
        customer = event_data.get("customer") or {}
        customer_code = customer.get("customer_code") if isinstance(customer, dict) else None
        if not customer_code:
            return None
        return (
            await self.db.execute(select(Organisation).where(Organisation.paystack_customer_code == customer_code))
        ).scalar_one_or_none()

    async def verify_transaction(self, org_id: uuid.UUID, reference: str) -> dict:
        """
        Verify a Paystack transaction reference after redirecting back from checkout.
        This lets the frontend confirm the upgrade immediately instead of waiting
        for the webhook to update the organisation.
        """
        from pypaystack2 import AsyncPaystackClient

        org = await self._get_org(org_id)
        client = AsyncPaystackClient(secret_key=settings.paystack_secret_key)
        response = await client.transactions.verify(reference)

        if not response.status:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Paystack verification failed: {response.message}",
            )

        # pypaystack2 sets .data to None when Paystack's JSON doesn't fit its
        # model (it doesn't for subscription charges), so read the raw JSON.
        raw = getattr(response, "raw", None)
        data = raw.get("data") if isinstance(raw, dict) and raw.get("data") else response.data
        payment_status = str(_read_value(data, "status") or "").lower().split(".")[-1]
        if payment_status != "success":
            logger.warning("verify %s rejected: Paystack status=%r", reference, _read_value(data, "status"))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Payment has not been completed yet.",
            )

        metadata = _metadata_dict(_read_value(data, "metadata"))
        metadata_org_id = metadata.get("org_id")
        plan = metadata.get("plan")
        interval = metadata.get("interval")

        # Fallback: detect plan from plan_code if missing from metadata
        # plan is a dict, a plan code string, or an SDK Plan object
        plan_ref = _read_value(data, "plan")
        found_plan_code = plan_ref if isinstance(plan_ref, str) else _read_value(plan_ref, "plan_code")
        if found_plan_code:
            matched = plan_for_code(found_plan_code)
            if matched:
                plan = plan or matched[0]
                interval = interval or matched[1]

        # Ultimate fallback: match the amount paid against the price list
        if not plan:
            amount_paid = _read_value(data, "amount")
            if amount_paid:
                for p_name in PAID_PLANS:
                    for p_interval in INTERVALS:
                        if price_kobo(p_name, p_interval) == amount_paid:
                            plan, interval = p_name, p_interval
                            break
                    if plan:
                        break

        # The charge.success webhook may already have recorded this payment
        if not plan:
            recorded = (
                await self.db.execute(
                    select(BillingTransaction).where(BillingTransaction.paystack_reference == str(reference))
                )
            ).scalar_one_or_none()
            if recorded and recorded.organisation_id == org.id:
                plan, interval = recorded.plan, recorded.billing_interval or interval

        customer_code = _read_value(data, "customer", "customer_code")

        if metadata_org_id and metadata_org_id != str(org_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This payment reference belongs to a different organisation.",
            )

        if plan not in PAID_PLANS:
            logger.warning(
                "verify %s rejected: no plan (metadata=%r, plan=%r, amount=%r)",
                reference,
                _read_value(data, "metadata"),
                plan_ref,
                _read_value(data, "amount"),
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Payment reference is not linked to a paid billing plan.",
            )

        interval = interval or "monthly"
        paid_at = _parse_paid_at(_read_value(data, "paid_at")) or datetime.now(timezone.utc)
        # Record the payment here too, so billing history doesn't depend on the
        # webhook arriving first. The unique reference keeps it to one row.
        recorded = await self._record_payment(
            org.id, reference, plan, interval, _read_value(data, "amount") or price_kobo(plan, interval), paid_at
        )
        org = await self._get_org(org_id)
        if customer_code and not org.paystack_customer_code:
            org.paystack_customer_code = customer_code
        starts_at = _parse_paid_at(metadata.get("starts_at"))
        if starts_at:
            await self._start_after_trial(
                org,
                plan,
                interval,
                starts_at,
                authorization_code=_read_value(data, "authorization", "authorization_code"),
                customer=customer_code or org.paystack_customer_code,
                create_subscription=recorded,
            )
        else:
            self._activate_plan(org, plan, interval, paid_at)
        await self.db.commit()
        await self.db.refresh(org)

        await self.notifications.fan_out_to_org_admins(
            org_id=org_id,
            actor_id=uuid.UUID(int=0),
            type="success",
            title=f"Plan upgraded to {PLAN_FEATURES[plan]['name']}",
            message="Your organisation's subscription is now active.",
            link="/admin/billing",
        )

        return {
            "verified": True,
            "reference": reference,
            "status": payment_status,
            "plan": org.plan,
            "subscription": await self.get_subscription(org_id),
        }

    # ── Webhook event handlers ────────────────────────────────────────────

    async def _record_payment(
        self, org_id: uuid.UUID, reference: str, plan: str, interval: str, amount_kobo: int, paid_at: datetime
    ) -> bool:
        """Add a payment to the ledger. False if this reference is already recorded."""
        self.db.add(
            BillingTransaction(
                organisation_id=org_id,
                paystack_reference=str(reference),
                plan=plan,
                billing_interval=interval,
                amount_kobo=amount_kobo,
                status="success",
                paid_at=paid_at,
            )
        )
        try:
            await self.db.commit()
            return True
        except IntegrityError:
            await self.db.rollback()
            return False

    async def handle_charge_success(self, event_data: dict) -> None:
        """
        charge.success — a payment completed: the first checkout charge, or a
        subscription renewal.

        The first charge carries our checkout metadata (org_id, plan,
        interval). Renewal charges are created by Paystack and carry none, so
        they are matched by customer code and plan code instead. Either way
        the charge is recorded in our own ledger and the plan's paid period
        is extended.

        Paystack retries webhook delivery, and retries can race each other,
        so this relies on the unique constraint on
        BillingTransaction.paystack_reference: inserting a reference that's
        already recorded raises IntegrityError, which we treat as "already
        processed" rather than repeating the plan update and notification.
        """
        metadata = _metadata_dict(event_data.get("metadata"))
        reference = event_data.get("reference")
        if reference is None:
            return

        org: Organisation | None = None
        plan = metadata.get("plan")
        interval = metadata.get("interval")
        org_id_str = metadata.get("org_id")

        if org_id_str:
            try:
                org = await self._get_org(uuid.UUID(org_id_str))
            except (ValueError, HTTPException):
                return
        else:
            org = await self._org_by_customer(event_data)

        plan_ref = event_data.get("plan")
        plan_code = plan_ref.get("plan_code") if isinstance(plan_ref, dict) else plan_ref
        matched = plan_for_code(plan_code) if isinstance(plan_code, str) else None
        if matched:
            plan = plan or matched[0]
            interval = interval or matched[1]

        if org is None or plan not in PAID_PLANS:
            logger.info(
                "charge.success %s ignored: org=%s plan=%s plan_code=%s",
                reference,
                getattr(org, "id", None),
                plan,
                plan_code,
            )
            return  # Not a Lawmate subscription charge — ignore
        interval = interval or org.billing_interval or "monthly"

        paid_at = _parse_paid_at(event_data.get("paid_at")) or datetime.now(timezone.utc)
        org_id = org.id
        is_renewal = not org_id_str

        recorded = await self._record_payment(
            org_id, reference, plan, interval, event_data.get("amount") or price_kobo(plan, interval), paid_at
        )
        if not recorded:
            logger.info("charge.success %s already recorded", reference)
            return  # Already processed this exact charge — retried delivery or verified at checkout
        logger.info("charge.success %s recorded: org=%s plan=%s/%s", reference, org_id, plan, interval)

        org = await self._get_org(org_id)
        starts_at = _parse_paid_at(metadata.get("starts_at")) if not is_renewal else None
        if starts_at:
            customer = event_data.get("customer") or {}
            customer_code = customer.get("customer_code") if isinstance(customer, dict) else None
            if customer_code and not org.paystack_customer_code:
                org.paystack_customer_code = customer_code
            authorization = event_data.get("authorization") or {}
            await self._start_after_trial(
                org,
                plan,
                interval,
                starts_at,
                authorization_code=authorization.get("authorization_code") if isinstance(authorization, dict) else None,
                customer=customer_code or org.paystack_customer_code,
                create_subscription=True,
            )
        else:
            self._activate_plan(org, plan, interval, paid_at)
        await self.db.commit()
        await self.notifications.fan_out_to_org_admins(
            org_id=org_id,
            actor_id=uuid.UUID(int=0),
            type="success",
            title=(
                f"{PLAN_FEATURES[plan]['name']} plan renewed"
                if is_renewal
                else f"Plan upgraded to {PLAN_FEATURES[plan]['name']}"
            ),
            message="Thank you — your payment was received.",
            link="/admin/billing",
        )

    async def handle_subscription_create(self, event_data: dict) -> None:
        """
        subscription.create — new subscription activated.
        Stores the subscription code so a later subscription.disable event
        can be checked against it — see handle_subscription_disable.
        """
        plan_code = (event_data.get("plan") or {}).get("plan_code")
        subscription_code = event_data.get("subscription_code")
        email_token = event_data.get("email_token")
        org = await self._org_by_customer(event_data)
        if not org:
            return
        # Paystack does not end the old subscription when a customer moves to
        # another plan or interval: both would keep charging. Stop the old one.
        old_code = org.paystack_subscription_code
        old_token = org.paystack_subscription_email_token
        if subscription_code and old_code and old_token and old_code != subscription_code:
            await self._disable_paystack_subscription(old_code, old_token)
        matched = plan_for_code(plan_code)
        if matched:
            plan, interval = matched
            org.plan = plan
            org.billing_interval = interval
            # trial_used is left alone: a firm that paid during its trial keeps
            # the trial until it ends (the paid charge itself ends a trial
            # otherwise, in _activate_plan).
            org.plan_expires_at = None
            org.plan_expiry_reason = None
        if subscription_code:
            org.paystack_subscription_code = subscription_code
        if email_token:
            org.paystack_subscription_email_token = email_token
        await self.db.commit()

    async def _disable_paystack_subscription(self, code: str, token: str) -> None:
        """Disable a superseded subscription. Logged, never raised: a webhook must not fail on it."""
        from pypaystack2 import AsyncPaystackClient

        try:
            client = AsyncPaystackClient(secret_key=settings.paystack_secret_key)
            response = await client.subscriptions.disable(code=code, token=token)
            if not response.status:
                logger.error("Paystack refused to disable superseded subscription %s: %s", code, response.message)
        except Exception:
            logger.exception("Could not disable superseded subscription %s", code)

    def _end_paid_access(self, org: Organisation, reason: str) -> datetime | None:
        """
        Stop the paid plan at the end of the period already paid for, or now
        if nothing is left of it. Returns when access ends (None = now).
        """
        now = datetime.now(timezone.utc)
        period_end = _aware(org.current_period_end)
        existing = _aware(org.plan_expires_at)
        end = max([d for d in (period_end, existing) if d is not None], default=None)
        org.paystack_subscription_code = None
        org.paystack_subscription_email_token = None
        if end is None or end <= now:
            self._downgrade_to_free(org)
            return None
        org.plan_expires_at = end
        org.plan_expiry_reason = org.plan_expiry_reason or reason
        return end

    async def handle_subscription_disable(self, event_data: dict) -> None:
        """
        subscription.disable — subscription cancelled or ended.
        The firm keeps the plan until the end of the period it paid for (or
        a failed renewal's grace period), then falls to Free.

        Switching plans (e.g. pro -> agency) creates a new subscription and
        handle_subscription_create disables the old one; Paystack doesn't guarantee delivery
        order between the two webhooks. If we have a stored subscription
        code for this org and it doesn't match the one being disabled, this
        event is for a subscription that's already been superseded — skip
        it rather than downgrading an org that just upgraded.
        """
        subscription_code = event_data.get("subscription_code")
        org = await self._org_by_customer(event_data)
        if not org:
            return

        if org.paystack_subscription_code and subscription_code and org.paystack_subscription_code != subscription_code:
            return  # Stale event for a subscription this org has already replaced

        self._end_paid_access(org, "cancelled")
        await self.db.commit()

    async def handle_payment_failed(self, event_data: dict) -> None:
        """
        invoice.payment_failed — a renewal charge failed.
        Keeps the plan for a grace period, then it falls to Free unless a new
        payment succeeds. Admins are told in-app and by email.
        """
        org = await self._org_by_customer(event_data)
        if not org or org.plan == "free":
            return
        subscription = event_data.get("subscription") or {}
        sub_code = subscription.get("subscription_code") if isinstance(subscription, dict) else None
        if org.paystack_subscription_code and sub_code and sub_code != org.paystack_subscription_code:
            return  # Failure on a subscription this org has already replaced

        now = datetime.now(timezone.utc)
        grace_end = now + timedelta(days=settings.billing_grace_days)
        existing = _aware(org.plan_expires_at)
        if existing is None or existing > grace_end:
            org.plan_expires_at = grace_end
        org.plan_expiry_reason = "payment_failed"
        await self.db.commit()

        ends = _aware(org.plan_expires_at)
        ends_label = _date_label(ends) if ends else "soon"
        plan_name = PLAN_FEATURES.get(org.plan, PLAN_FEATURES["free"])["name"]
        await self.notifications.fan_out_to_org_admins(
            org_id=org.id,
            actor_id=uuid.UUID(int=0),
            type="warning",
            title="Subscription payment failed",
            message=(
                f"We couldn't renew your {plan_name} plan. Update your payment by " f"{ends_label} to keep your plan."
            ),
            link="/admin/billing",
        )
        await _email_org_admins(
            self.db,
            org,
            lambda admin: email_service.send_payment_failed_email(
                to=admin.email,
                name=admin.full_name,
                org_name=org.name,
                plan_name=plan_name,
                grace_ends=ends_label,
                billing_url=f"{settings.frontend_url}/#/admin/billing",
            ),
        )

    # ── Plan information ──────────────────────────────────────────────────

    async def get_subscription(self, org_id: uuid.UUID) -> dict:
        """
        Return current subscription details for the org.
        Includes plan limits, current usage and Paystack customer info.
        """
        from sqlalchemy import func

        from app.models.matter import Matter, MatterStatus
        from app.models.user import OrganisationMember

        org = await self._get_org(org_id)
        effective_plan, features = get_effective_plan(org)
        now = datetime.now(timezone.utc)
        trial_active = (
            org.trial_ends_at is not None
            and org.trial_ends_at.replace(tzinfo=timezone.utc) > now
            and not org.trial_used
        )
        trial_days_remaining = (
            max(0, math.ceil((org.trial_ends_at.replace(tzinfo=timezone.utc) - now).total_seconds() / 86400))
            if trial_active
            else None
        )
        # Use the stored plan's price (not the trial plan's ₦0) so the UI
        # shows what they'll pay when they upgrade, not "Free" while on trial.
        stored_plan = org.plan if not plan_has_expired(org, now) else "free"
        interval = org.billing_interval or "monthly"
        stored_plan_config = PLAN_FEATURES.get(stored_plan, PLAN_FEATURES["free"])
        amount_kobo = stored_plan_config["prices_kobo"].get(interval, stored_plan_config["amount_kobo"])

        seats_used = (
            await self.db.execute(
                select(func.count()).select_from(OrganisationMember).where(OrganisationMember.organisation_id == org_id)
            )
        ).scalar_one()
        matters_used = (
            await self.db.execute(
                select(func.count())
                .select_from(Matter)
                .where(
                    Matter.organisation_id == org_id,
                    Matter.status != MatterStatus.archived,
                )
            )
        ).scalar_one()
        max_seats = features["max_seats"]
        max_matters = features["max_matters"]
        expires = _aware(org.plan_expires_at)

        return {
            "plan": stored_plan,
            "effective_plan": effective_plan,
            "plan_name": PLAN_FEATURES.get(effective_plan, PLAN_FEATURES["free"])["name"],
            "billing_interval": org.billing_interval if stored_plan != "free" else None,
            "amount_kobo": amount_kobo,
            "amount_ngn": amount_kobo / 100,
            "trial_active": trial_active,
            "trial_ends_at": org.trial_ends_at.isoformat() if org.trial_ends_at else None,
            "trial_days_remaining": trial_days_remaining,
            "current_period_end": org.current_period_end.isoformat() if org.current_period_end else None,
            "plan_expires_at": expires.isoformat() if expires and stored_plan != "free" else None,
            "plan_expiry_reason": org.plan_expiry_reason if stored_plan != "free" else None,
            "features": {k: v for k, v in features.items() if k not in NON_FEATURE_KEYS},
            "limits": {"max_matters": max_matters, "max_seats": max_seats},
            "usage": {"seats": seats_used, "active_matters": matters_used},
            "over_limit": {
                "seats": max_seats is not None and seats_used > max_seats,
                "matters": max_matters is not None and matters_used > max_matters,
            },
            "paystack_customer_code": org.paystack_customer_code,
            "paystack_public_key": settings.paystack_public_key,
            "can_cancel": bool(org.paystack_subscription_code and org.paystack_subscription_email_token),
        }

    async def get_billing_history(self, org_id: uuid.UUID) -> list[dict]:
        """
        Return the org's own payment history from our BillingTransaction
        ledger — no Paystack API call or redirect needed.
        """
        result = await self.db.execute(
            select(BillingTransaction)
            .where(BillingTransaction.organisation_id == org_id)
            .order_by(BillingTransaction.paid_at.desc())
        )
        return [
            {
                "id": str(t.id),
                "reference": t.paystack_reference,
                "plan": t.plan,
                "plan_name": PLAN_FEATURES.get(t.plan, PLAN_FEATURES["free"])["name"],
                "billing_interval": t.billing_interval,
                "amount_kobo": t.amount_kobo,
                "amount_ngn": t.amount_kobo / 100,
                "status": t.status,
                "paid_at": t.paid_at.isoformat(),
            }
            for t in result.scalars().all()
        ]

    async def cancel_subscription(self, org_id: uuid.UUID) -> dict:
        """
        Cancel the org's active Paystack subscription directly via the API
        and downgrade to Free — the customer never has to leave the app.
        """
        from pypaystack2 import AsyncPaystackClient

        org = await self._get_org(org_id)
        if not org.paystack_subscription_code or not org.paystack_subscription_email_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No active subscription to cancel.",
            )

        client = AsyncPaystackClient(secret_key=settings.paystack_secret_key)
        response = await client.subscriptions.disable(
            code=org.paystack_subscription_code,
            token=org.paystack_subscription_email_token,
        )
        if not response.status:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Paystack cancellation failed: {response.message}",
            )

        access_until = self._end_paid_access(org, "cancelled")
        await self.db.commit()

        if access_until:
            message = (
                f"Your plan stays active until {_date_label(access_until)}, "
                "then your organisation moves to the Free plan."
            )
        else:
            message = "Your organisation has been moved to the Free plan."
        await self.notifications.fan_out_to_org_admins(
            org_id=org_id,
            actor_id=uuid.UUID(int=0),
            type="info",
            title="Subscription cancelled",
            message=message,
            link="/admin/billing",
        )

        return {
            "cancelled": True,
            "plan": org.plan,
            "access_until": access_until.isoformat() if access_until else None,
        }

    # ── Feature flag admin override ───────────────────────────────────────

    async def set_feature_flags(
        self,
        org_id: uuid.UUID,
        flags: dict,
    ) -> dict:
        """
        Platform admin: override specific feature flags for an org.
        Only keys present in PLAN_FEATURES are accepted.
        Pass null to clear all overrides and revert to plan defaults.
        """
        org = await self._get_org(org_id)
        valid_keys = {k for k in PLAN_FEATURES["free"] if k not in (*NON_FEATURE_KEYS, "max_matters", "max_seats")}
        invalid = set(flags.keys()) - valid_keys
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid feature keys: {invalid}. Valid: {valid_keys}",
            )
        org.feature_flags = flags if flags else None
        await self.db.commit()
        _, features = get_effective_plan(org)
        return features

    # ── Plan enforcement ──────────────────────────────────────────────────

    async def check_matter_limit(self, org_id: uuid.UUID) -> None:
        """
        Raise 402 if the org has reached the matter limit for their plan.
        Called before creating a new matter.

        Locks the organisation row for the rest of the caller's transaction
        so two concurrent creates for the same org can't both pass the count
        check before either commits — see _get_org's for_update.
        """
        from sqlalchemy import func

        from app.models.matter import Matter, MatterStatus

        org = await self._get_org(org_id, for_update=True)
        # plan_config = PLANS.get(org.plan, PLANS["free"])
        _, features = get_effective_plan(org)
        max_matters = features["max_matters"]

        if max_matters is None:
            return  # Unlimited

        count_result = await self.db.execute(
            select(func.count())
            .select_from(Matter)
            .where(
                Matter.organisation_id == org_id,
                Matter.status != MatterStatus.archived,
            )
        )
        count = count_result.scalar_one()

        if count >= max_matters:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=(
                    f"Your {_plan_label(org)} plan allows up to {max_matters} active matters. "
                    f"Upgrade to a paid plan for unlimited matters."
                ),
            )

    async def check_seat_limit(self, org_id: uuid.UUID) -> None:
        """
        Raise 402 if the org has reached the seat limit for their plan.
        Called before inviting a new member.

        Locks the organisation row for the rest of the caller's transaction
        so two concurrent invites for the same org can't both pass the count
        check before either commits — see _get_org's for_update.
        """
        from sqlalchemy import func

        from app.models.user import OrganisationMember

        org = await self._get_org(org_id, for_update=True)
        _, features = get_effective_plan(org)
        max_seats = features["max_seats"]

        if max_seats is None:
            return  # Unlimited

        count_result = await self.db.execute(
            select(func.count()).select_from(OrganisationMember).where(OrganisationMember.organisation_id == org_id)
        )
        count = count_result.scalar_one()

        if count >= max_seats:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=(
                    f"Your {_plan_label(org)} plan allows up to {max_seats} seats. "
                    f"Upgrade to a larger plan to add more people."
                ),
            )

    async def check_feature_access(
        self,
        org_id: uuid.UUID,
        feature: Literal["drive_integration", "reports", "leads"],
    ) -> None:
        """
        Raise 402 if the org's plan doesn't include the requested feature.
        Called before Drive/Docs/Gmail API operations, report generation and
        every Leads endpoint.
        """
        org = await self._get_org(org_id)
        _, features = get_effective_plan(org)

        if not features.get(feature):
            if feature == "leads":
                # Solo is a paid plan without Leads, so "upgrade to a paid
                # plan" would be wrong here.
                raise HTTPException(
                    status_code=status.HTTP_402_PAYMENT_REQUIRED,
                    detail=(
                        f"Leads is not available on the {_plan_label(org)} plan. "
                        "Upgrade to Professional or higher to track leads."
                    ),
                )
            feature_label = feature.replace("_", " ").title()
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=(
                    f"{feature_label} is not available on the {_plan_label(org)} plan. "
                    f"Upgrade to a paid plan to access this feature."
                ),
            )
