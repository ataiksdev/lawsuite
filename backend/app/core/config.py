from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # Database
    database_url: str
    database_url_sync: str

    @property
    def async_database_url(self) -> str:
        """
        Ensures the database URL is using the asyncpg driver.
        Render provides `postgres://` URLs, but SQLAlchemy 2.0+ requires `postgresql+asyncpg://`.
        """
        url = self.database_url
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    @property
    def sync_database_url(self) -> str:
        """
        Ensures the database URL is using the psycopg2 driver for sync operations (like migrations).
        Render provides `postgres://` URLs, but we want `postgresql+psycopg2://`.
        """
        url = self.database_url_sync
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+psycopg2://", 1)
        elif url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
        return url

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Auth
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 30
    rate_limit_enabled: bool = True
    stream_ticket_ttl_seconds: int = 30

    # Encryption (Fernet key for OAuth tokens at rest)
    encryption_key: str

    # Google OAuth
    google_client_id: str = ""
    # Gmail thread linking needs restricted Google scopes (gmail.readonly,
    # gmail.send) and a yearly third-party security assessment. Off until
    # that is done; when off, Lawmate does not ask for Gmail access at all.
    gmail_enabled: bool = False
    google_client_secret: str = ""
    google_redirect_uri: str = ""  # http://localhost:8000/integrations/google/callback"
    google_signin_redirect_uri: str = ""

    trial_days: int = 30
    # paystack
    paystack_secret_key: str = ""
    paystack_public_key: str = ""
    paystack_free_plan_code: str = ""  # unused: the Free plan is never charged
    # One Paystack plan per paid tier and billing interval. Internal plan keys
    # are kept stable for existing data: "pro" is sold as Professional and
    # "agency" as Chambers. Amounts live in app/services/billing_service.py
    # and must equal the amount of the matching Paystack plan.
    paystack_solo_plan_code: str = ""
    paystack_solo_annual_plan_code: str = ""
    paystack_pro_plan_code: str = ""
    paystack_pro_annual_plan_code: str = ""
    paystack_firm_plan_code: str = ""
    paystack_firm_annual_plan_code: str = ""
    paystack_agency_plan_code: str = ""
    paystack_agency_annual_plan_code: str = ""
    # Days a firm keeps its paid plan after a renewal payment fails
    billing_grace_days: int = 7

    # Email — SMTP (e.g. Gmail App Password, for local/dev testing)
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""

    # Email (Resend — https://resend.com)
    resend_api_key: str = ""
    emails_from_address: str = ""
    emails_from_name: str = "Lawmate"

    # App
    app_env: str = "development"
    app_url: str = "http://localhost:8000"
    # Run the daily/weekly jobs inside the API (app/workers/scheduler.py).
    # Unset = on in staging and production only.
    scheduler_enabled: bool | None = None
    frontend_url: str = ""
    # Dev-only default. Production MUST override this via the CORS_ORIGINS
    # env var (see main.py's startup check) — set it to the real frontend
    # origin(s), e.g. ["https://lawmate.com.ng"]. Add your own tunnel/LAN
    # origins locally via .env rather than committing them here.
    cors_origins: List[str] = [
        "http://localhost:3000",
    ]

    # Platform admin — your own org's UUID (the SaaS operator)
    # Set this after you register your own account
    platform_admin_org_id: str = ""

    # Supabase Storage — organisation logo uploads only (the app's primary
    # DB connection is plain Postgres via DATABASE_URL, not necessarily this
    # same Supabase project). Logo upload is disabled until both are set.
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_logos_bucket: str = "org-logos"

    @property
    def is_supabase_storage_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_role_key)

    # Local filesystem storage for organisation logos — used instead of
    # Supabase Storage when set (the desktop build points this at a
    # directory under its own userData folder, since it's a single-tenant
    # local install with no reason to depend on an external cloud service
    # for something this small). Never set in the hosted environment:
    # Render's filesystem is ephemeral, so uploads would be lost on deploy.
    local_storage_dir: str = ""

    @property
    def is_local_storage_configured(self) -> bool:
        return bool(self.local_storage_dir)

    @property
    def is_redis_configured(self) -> bool:
        """True only when REDIS_URL was set explicitly. Staging and production on
        Render run a single web instance with no Redis, so rate limits and SSE
        stream tickets fall back to in-process memory there."""
        return "redis_url" in self.model_fields_set

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def is_staging(self) -> bool:
        return self.app_env == "staging"

    @property
    def run_scheduler(self) -> bool:
        if self.scheduler_enabled is not None:
            return self.scheduler_enabled
        return self.is_production or self.is_staging

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"


settings = Settings()
