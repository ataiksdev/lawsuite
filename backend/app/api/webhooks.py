# backend/app/api/webhooks.py
import asyncio
import hmac
import json
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status
from sqlalchemy import select

from app.core.database import AsyncSessionLocal, _reset_rls_bypass
from app.models.organisation import Organisation

logger = logging.getLogger(__name__)

router = APIRouter()


# ─── Google Drive webhook ─────────────────────────────────────────────────────


@router.post("/google-drive")
async def google_drive_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
):
    """
    Receives push notifications from the Google Drive API.

    Google sends change metadata in HTTP headers, not the body.
    We must respond with 200 within a few seconds or Google will retry.
    Heavy work (Drive Activity API call, DB write) is deferred to Celery.

    Relevant headers:
      x-goog-channel-id      — our channel ID (encodes org_id)
      x-goog-channel-token   — the secret we set when creating the channel
                               (see GoogleDriveService.register_webhook_channel)
      x-goog-resource-id     — the Drive resource that changed (file ID)
      x-goog-resource-state  — "sync" (initial ping) or "change"
      x-goog-changed         — what changed: "content", "properties", etc.
    """
    resource_state = request.headers.get("x-goog-resource-state")
    channel_id = request.headers.get("x-goog-channel-id", "")
    channel_token = request.headers.get("x-goog-channel-token", "")
    resource_id = request.headers.get("x-goog-resource-id", "")

    if resource_state == "sync":
        return Response(status_code=200)

    if resource_state == "change" and channel_id and resource_id:
        org_id = await _verify_channel_and_get_org_id(channel_id, channel_token)
        if org_id is None:
            # Either no channel matches, or the token doesn't match what we
            # set at registration — don't schedule any work for a call that
            # isn't provably from Google.
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid channel token")

        background_tasks.add_task(
            _enqueue_drive_change,
            org_id=org_id,
            resource_id=resource_id,
        )

    return Response(status_code=200)


async def _verify_channel_and_get_org_id(channel_id: str, channel_token: str) -> str | None:
    async with AsyncSessionLocal() as db:
        # Bypasses get_db(), so this pooled connection may still carry
        # another request's RLS GUCs (connection-scoped) -- reset first.
        await _reset_rls_bypass(db)
        result = await db.execute(select(Organisation).where(Organisation.drive_webhook_channel_id == channel_id))
        org = result.scalar_one_or_none()
        if not org:
            return None
        # Channels registered before this check shipped have no stored
        # token yet — accept them as-is (they'll get one automatically on
        # their next renewal, see workers/tasks.py) rather than breaking
        # every org's Drive sync until then. Once a token IS on record,
        # enforce it strictly.
        if org.drive_webhook_token and not hmac.compare_digest(org.drive_webhook_token, channel_token):
            return None
        return str(org.id)


_background_jobs: set = set()


async def _enqueue_drive_change(org_id: str, resource_id: str) -> None:
    from app.core.config import settings
    from app.workers.tasks import _process_drive_change, process_drive_change

    if not settings.is_redis_configured:
        # No Celery broker in staging/production: process it in this process.
        job = asyncio.create_task(_process_drive_change(file_id=resource_id, org_id=org_id, task=None))
        _background_jobs.add(job)  # keep a reference until it finishes
        job.add_done_callback(_background_jobs.discard)
        return
    process_drive_change.delay(
        file_id=resource_id,
        org_id=org_id,
    )


# ─── Paystack webhook ─────────────────────────────────────────────────────────


@router.post("/paystack")
async def paystack_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
):
    """
    Receives event notifications from Paystack.

    Security:
      - Signature is verified using HMAC SHA512 with the Paystack secret key
      - The raw request body is used for signing (not re-serialised JSON)
      - We return 200 immediately; heavy DB work is done in a background task

    Key events handled:
      charge.success        — payment completed, activate plan
      subscription.create   — new subscription created
      subscription.disable  — subscription cancelled → access until the paid period ends
      invoice.payment_failed — renewal failed → grace period, admins warned

    Paystack retries failed webhooks every 3 minutes for the first 4 attempts,
    then hourly for up to 72 hours. Idempotency is handled by the event handlers.

    See: https://paystack.com/docs/payments/webhooks/
    """
    payload = await request.body()
    signature = request.headers.get("x-paystack-signature", "")

    # Always verify before processing
    from app.services.billing_service import verify_paystack_signature

    if not verify_paystack_signature(payload, signature):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Paystack signature",
        )

    try:
        event = json.loads(payload)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload",
        )

    event_type = event.get("event")
    event_data = event.get("data", {})

    background_tasks.add_task(
        _handle_paystack_event,
        event_type=event_type,
        event_data=event_data,
    )

    # Respond quickly — Paystack expects 200 within 30 seconds
    return Response(status_code=200)


async def _handle_paystack_event(event_type: str, event_data: dict) -> None:
    """
    Process a Paystack webhook event asynchronously.
    Runs as a FastAPI BackgroundTask after the 200 response is sent.
    """
    from app.services.billing_service import BillingService

    logger.info("Paystack webhook received: %s", event_type)
    async with AsyncSessionLocal() as db:
        await _reset_rls_bypass(db)
        service = BillingService(db)

        if event_type == "charge.success":
            await service.handle_charge_success(event_data)

        elif event_type == "subscription.create":
            await service.handle_subscription_create(event_data)

        elif event_type == "subscription.disable":
            await service.handle_subscription_disable(event_data)

        elif event_type == "invoice.payment_failed":
            # Start the grace period and warn the firm's admins
            await service.handle_payment_failed(event_data)

        # Other events (transfer.success etc.) are ignored for now
