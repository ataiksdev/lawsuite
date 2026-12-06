# backend/app/api/billing.py
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import DB, AdminUser, AuthUser
from app.services.billing_service import BillingService

router = APIRouter()


class CheckoutRequest(BaseModel):
    # "solo" = Solo, "pro" = Professional, "firm" = Firm, "agency" = Chambers
    plan: Literal["solo", "pro", "firm", "agency"]
    interval: Literal["monthly", "annually"] = "monthly"


@router.post("/checkout", response_model=dict)
async def create_checkout(
    payload: CheckoutRequest,
    current_user: AdminUser,
    db: DB,
):
    """
    Initialise a Paystack subscription checkout for the current organisation.
    Admin only.

    Returns an authorization_url — redirect the user there to complete payment.
    After payment, Paystack calls POST /webhooks/paystack and we activate the plan.

    Flow:
      1. Frontend calls POST /billing/checkout with {"plan": "pro"}
      2. Backend initialises a Paystack transaction, returns authorization_url
      3. Frontend redirects user to authorization_url
      4. User completes payment on Paystack-hosted page
      5. Paystack sends charge.success webhook → plan activated
      6. Paystack redirects user to /admin/billing?reference=xxx
    """
    from sqlalchemy import select

    from app.models.user import User

    # Fetch the admin user's email for Paystack customer creation
    user_result = await db.execute(select(User).where(User.id == current_user.user_id))
    user = user_result.scalar_one()

    service = BillingService(db)

    # Ensure Paystack customer exists for this org
    await service.get_or_create_customer(
        org_id=current_user.org_id,
        email=user.email,
        name=user.full_name,
    )

    callback_url = f"{settings.frontend_url}/#/admin/billing?paystack=success"

    result = await service.initialize_subscription(
        org_id=current_user.org_id,
        plan=payload.plan,
        callback_url=callback_url,
        user_email=user.email,
        interval=payload.interval,
    )

    return result


@router.get("/verify", response_model=dict)
async def verify_checkout(
    current_user: AdminUser,
    db: DB,
    reference: str = Query(..., min_length=3),
):
    """
    Verify a Paystack checkout reference after redirect.
    Admin only because plan changes affect the whole organisation.
    """
    service = BillingService(db)
    return await service.verify_transaction(current_user.org_id, reference)


@router.get("/subscription", response_model=dict)
async def get_subscription(current_user: AuthUser, db: DB):
    """
    Return the current plan, limits, and Paystack customer code
    for the current organisation.
    """
    service = BillingService(db)
    return await service.get_subscription(current_user.org_id)


@router.get("/history", response_model=list[dict])
async def billing_history(current_user: AuthUser, db: DB):
    """
    Return the current organisation's payment history — sourced entirely
    from our own ledger, no Paystack API call involved.
    """
    service = BillingService(db)
    return await service.get_billing_history(current_user.org_id)


@router.post("/cancel", response_model=dict)
async def cancel_subscription(current_user: AdminUser, db: DB):
    """
    Cancel the current organisation's active Paystack subscription. The
    firm keeps its plan until the end of the period already paid for, then
    moves to Free. Admin only. The customer never leaves the app.
    """
    service = BillingService(db)
    return await service.cancel_subscription(current_user.org_id)
