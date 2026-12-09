# backend/tests/conftest.py
from unittest.mock import patch

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

# Import models via separate namespace to prevent shadowing 'app' instance
from app import models as _models  # noqa: F401
from app.core.config import settings
from app.core.database import Base, get_db
from app.core.rate_limit import limiter
from app.main import app as main_app


@pytest_asyncio.fixture(autouse=True)
def mock_resend():
    """Globally mock Resend to avoid API calls and errors in tests."""
    with patch("resend.Emails.send") as mock_send:
        yield mock_send


@pytest_asyncio.fixture(autouse=True)
def mock_smtp():
    """Globally mock SMTP sends to avoid real network calls in tests."""
    with patch("app.services.email_service._send_via_smtp") as mock_send:
        yield mock_send


@pytest_asyncio.fixture(autouse=True)
def force_resend_backend(monkeypatch):
    """
    Tests must be deterministic regardless of a developer's local .env — a
    dev who has filled in SMTP_* for local Gmail testing would otherwise
    silently flip every email-sending test from the mock_resend path to the
    mock_smtp path. Force the Resend path (guaranteed configured) so
    existing tests asserting on mock_resend keep working everywhere.
    """
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "smtp_user", "")
    monkeypatch.setattr(settings, "smtp_password", "")
    monkeypatch.setattr(settings, "resend_api_key", "test-resend-key")


@pytest_asyncio.fixture(autouse=True)
def disable_rate_limiting(monkeypatch):
    """
    Tests hammer /auth/login and friends far faster than a real client would
    (e.g. test_role_permissions.py logs in many users back-to-back) — without
    this they'd start intermittently hitting the real rate limits and flake.
    """
    monkeypatch.setattr(limiter, "enabled", False)


@pytest_asyncio.fixture(autouse=True)
def force_supabase_storage_unconfigured(monkeypatch):
    """
    Same reasoning as force_resend_backend: a dev with real
    SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY in their local .env would
    otherwise silently flip logo-upload tests from "storage not configured"
    to real (or malformed) outbound requests. Tests that need storage to
    look configured patch these back within their own `with patch(...)`
    block, which overrides this for their duration only.
    """
    monkeypatch.setattr(settings, "supabase_url", "")
    monkeypatch.setattr(settings, "supabase_service_role_key", "")


# Separate test database. Built from database_url_sync (the admin/owner role
# Alembic uses) rather than database_url (the app's least-privilege runtime
# role) because this fixture does a full drop_all/create_all per test --
# schema DDL that the restricted app role deliberately can't do under RLS.
from sqlalchemy.engine import make_url  # noqa: E402

_admin_url = make_url(settings.database_url_sync).set(drivername="postgresql+asyncpg")
TEST_DATABASE_URL = _admin_url.set(database=f"{_admin_url.database}_test").render_as_string(hide_password=False)


def _ensure_test_database() -> None:
    """Create the *_test database if it doesn't exist yet, so a fresh CI
    Postgres (or a new laptop) needs no manual setup step."""
    import psycopg2
    from psycopg2 import sql

    admin = make_url(settings.database_url_sync)
    test_db = f"{admin.database}_test"
    conn = psycopg2.connect(
        host=admin.host,
        port=admin.port or 5432,
        user=admin.username,
        password=admin.password,
        dbname=admin.database,
    )
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (test_db,))
            if cur.fetchone() is None:
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(test_db)))
    finally:
        conn.close()


_ensure_test_database()


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    """
    Provides a clean database and session per test.
    Using a fresh engine per test on Windows to avoid event loop conflicts.
    """
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool, echo=False)

    # Initialize DB for this test run
    async with engine.begin() as conn:
        # We drop/create every time to ensure absolute isolation on a fresh engine
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    #  async with engine.connect() as connection:
    session = AsyncSession(bind=engine, expire_on_commit=False)
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncClient:
    """Provides an AsyncClient with the database session overriden."""

    async def override_get_db():
        yield db_session

    main_app.dependency_overrides[get_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=main_app),
        # https, not http: the refresh-token cookie is Secure-flagged, and
        # httpx's cookie jar (like a real browser) won't send a Secure
        # cookie back over a plain-http origin — ASGITransport never makes
        # a real network call either way, so the scheme here is free to pick.
        base_url="https://test",
    ) as ac:
        yield ac

    main_app.dependency_overrides.clear()
