import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.core.config import settings
from app.core.rate_limit import limiter

# App loggers (billing, webhooks) report at INFO; without this only warnings show.
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

# ─── Auth Environment ────────────────────────────────────────────────────────
# Allow non-HTTPS for OAuthlib (required for local Google OAuth flow)
if settings.is_development:
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"


_DEV_CORS_ORIGINS = ["http://localhost:3000"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    if (settings.is_production or settings.is_staging) and not settings.paystack_secret_key:
        raise RuntimeError(
            f"PAYSTACK_SECRET_KEY must be set in {settings.app_env} — an empty key "
            "would make Paystack webhook signature verification forgeable."
        )
    if settings.is_staging and not settings.paystack_secret_key.startswith("sk_test_"):
        # Staging must never be able to take real money.
        raise RuntimeError("Staging must use a Paystack TEST secret key (sk_test_...), never a live key.")
    if settings.is_production and (not settings.cors_origins or settings.cors_origins == _DEV_CORS_ORIGINS):
        raise RuntimeError(
            "CORS_ORIGINS must be set to the production frontend origin(s) — "
            "it is currently empty or still the local-dev default."
        )
    scheduler = None
    if settings.run_scheduler:
        from app.workers.scheduler import scheduler_loop

        scheduler = asyncio.create_task(scheduler_loop())
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await scheduler


app = FastAPI(
    title="Lawmate API",
    version="0.1.0",
    docs_url="/docs" if settings.is_development else None,
    redoc_url="/redoc" if settings.is_development else None,
    openapi_url="/openapi.json" if settings.is_development else None,
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serves logos uploaded via LocalStorageService (desktop build only — see
# app/services/local_storage_service.py). Directory is created up front
# since StaticFiles refuses to mount a path that doesn't exist yet.
if settings.is_local_storage_configured:
    os.makedirs(settings.local_storage_dir, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=settings.local_storage_dir), name="uploads")


# ─── Health ───────────────────────────────────────────────────────────────────


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "env": settings.app_env}


# ─── Routers ──────────────────────────────────────────────────────────────────

from app.api import (
    admin,
    audit_logs,
    auth,
    billing,
    calendar,
    clients,
    disbursements,
    documents,
    fee_arrangements,
    integrations,
    invoice_payments,
    invoices,
    leads,
    matters,
    notes,
    notifications,
    reports,
    search,
    sync,
    tasks,
    webhooks,
)

app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(clients.router, prefix="/clients", tags=["clients"])
app.include_router(leads.router, prefix="/leads", tags=["leads"])
app.include_router(matters.router, prefix="/matters", tags=["matters"])

# Tasks are mounted under /matters (nested routes) AND /tasks (overdue endpoint)
app.include_router(tasks.router, prefix="/matters", tags=["tasks"])
app.include_router(tasks.router, prefix="/tasks", tags=["tasks"], include_in_schema=False)
app.include_router(calendar.router, prefix="/calendar", tags=["calendar"])
app.include_router(documents.router, prefix="/matters", tags=["documents"])
app.include_router(documents.templates_router, prefix="/documents", tags=["documents"])
app.include_router(integrations.router, prefix="/integrations", tags=["integrations"])
app.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])
app.include_router(reports.router, prefix="/reports", tags=["reports"])
app.include_router(billing.router, prefix="/billing", tags=["billing"])
app.include_router(admin.router, prefix="/admin", tags=["admin"])
app.include_router(notifications.router, prefix="/notifications", tags=["notifications"])
app.include_router(notes.router, prefix="/notes", tags=["notes"])
app.include_router(fee_arrangements.router, prefix="/matters", tags=["invoicing"])
app.include_router(disbursements.router, prefix="/matters", tags=["invoicing"])
app.include_router(invoices.router, prefix="/invoices", tags=["invoicing"])
app.include_router(invoice_payments.router, prefix="/invoice-payments", tags=["invoicing"])
app.include_router(search.router, prefix="/search", tags=["search"])
app.include_router(audit_logs.router, prefix="/audit-logs", tags=["audit-logs"])
app.include_router(sync.router, prefix="/sync", tags=["sync"])
