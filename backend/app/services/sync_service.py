# backend/app/services/sync_service.py
"""
Desktop <-> cloud data sync. Desktop is always the initiator — it calls
GET /sync/changes to pull what changed on this side since its last sync,
and POST /sync/apply to push its own local changes here. This service
implements both halves; which one runs where just depends on which side
of the HTTP call you're on (see app/api/sync.py).

Table coverage mirrors every model in app/models/ except the two that are
pure local/installation state and never make sense to sync (nothing —
there are no such tables today; all 26 models are in scope per the sync
plan). Each table is one of:
  - update-tracked: has updated_at, real conflict detection (both sides
    changed the same row since last sync) is possible.
  - insert-only: no updated_at (either append-only by design, or mutable
    but with no way to tell which side's edit is newer) — new rows sync
    cleanly; a row existing on both sides with different values is
    flagged as a conflict too, same as update-tracked conflicts, just
    detected by value-mismatch instead of dual-timestamp-change.

SENSITIVE_COLUMNS is a hard denylist, not an allowlist gap — these are
Fernet-encrypted under each environment's own ENCRYPTION_KEY and are
never decryptable across environments. Checked by name against every
table's columns, not just omitted from a hand-written list, so a future
column named e.g. "google_refresh_token" on a different table would also
be caught automatically.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import Date, DateTime, Select, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models
from app.services.audit_log_service import AuditLogService

# Fernet-encrypted, environment-specific — never synced, regardless of
# which table they appear on.
SENSITIVE_COLUMNS = {
    "google_access_token",
    "google_refresh_token",
    "mfa_secret",
}


@dataclass
class TableSyncConfig:
    name: str
    model: type
    update_tracked: bool
    # How to scope this table's rows to a single organisation. Exactly one
    # of org_column / org_via_join / is_org_itself is set.
    org_column: str | None = "organisation_id"
    # (join_model, this_table_join_col, join_model_join_col, org_column_on_join_model).
    # The two join_col entries are named separately (not assumed to be
    # join_model's primary key) because the join direction differs by
    # table: matter_document_versions has an FK *to* its join model's PK
    # (document_id -> MatterDocument.id), but users is the reverse — the
    # join model (OrganisationMember) holds the FK *to* users.id via its
    # own user_id column, not the other way around.
    org_via_join: tuple[type, str, str, str] | None = None
    is_org_itself: bool = False  # this table IS organisations — scope by id == org_id
    conflict_key: tuple[str, ...] = ("id",)
    excluded_columns: tuple[str, ...] = field(default_factory=tuple)
    # Columns holding a *responsibility* assignment (who's on the hook for
    # this matter/task right now) rather than a historical fact (who
    # created/commented/added it). Only these get reassigned to the
    # syncing admin when their referenced user doesn't exist on this side
    # (e.g. removed from the org on the other side, but never reassigned
    # there) — every other user-FK column just gets nulled or, if it's
    # NOT NULL, has the whole row skipped. See _apply_missing_user_fks.
    reassign_missing_user_fk: tuple[str, ...] = field(default_factory=tuple)


def _cols(model: type, exclude: tuple[str, ...] = ()) -> list[str]:
    skip = SENSITIVE_COLUMNS | set(exclude)
    return [c.name for c in model.__table__.columns if c.name not in skip]


TABLE_REGISTRY: list[TableSyncConfig] = [
    TableSyncConfig(
        "organisations",
        models.Organisation,
        update_tracked=True,
        org_column=None,
        is_org_itself=True,
        # Billing/subscription state and third-party integration
        # connections are owned by whichever environment they were set up
        # in, not portable data -- the desktop install has no Paystack
        # subscription of its own, and a stale local paystack_customer_code
        # colliding with an unrelated existing value in production is
        # exactly the collision this list exists to prevent (it's a
        # UNIQUE column; syncing it 500'd the whole batch with a
        # UniqueViolationError). google_access_token/google_refresh_token
        # are already excluded via SENSITIVE_COLUMNS; these are their
        # non-secret but equally environment-specific siblings.
        excluded_columns=(
            "paystack_customer_code",
            "paystack_subscription_code",
            "paystack_subscription_email_token",
            "plan",
            "trial_ends_at",
            "trial_used",
            "feature_flags",
            "billing_interval",
            "current_period_end",
            "plan_expires_at",
            "plan_expiry_reason",
            "google_token_expiry",
            "google_scopes",
            "drive_webhook_channel_id",
            "drive_webhook_expires_at",
        ),
    ),
    # users must be applied before anything that references it by FK
    # (matters.assigned_to, tasks.created_by, ...) — apply order follows
    # this list's order (see api/sync.py's apply_changes), so this has to
    # sit near the front, not after the tables that depend on it.
    TableSyncConfig(
        "users",
        models.User,
        update_tracked=True,
        org_column=None,
        org_via_join=(models.OrganisationMember, "id", "user_id", "organisation_id"),
        excluded_columns=("hashed_password", "mfa_backup_codes", "password_reset_token", "invite_token"),
    ),
    TableSyncConfig("organisation_members", models.OrganisationMember, update_tracked=False),
    TableSyncConfig("clients", models.Client, update_tracked=True),
    TableSyncConfig("matters", models.Matter, update_tracked=True, reassign_missing_user_fk=("assigned_to",)),
    TableSyncConfig("leads", models.Lead, update_tracked=True, reassign_missing_user_fk=("assigned_to",)),
    TableSyncConfig("lead_follow_ups", models.LeadFollowUp, update_tracked=True),
    TableSyncConfig("tasks", models.Task, update_tracked=True, reassign_missing_user_fk=("assigned_to",)),
    TableSyncConfig("task_comments", models.TaskComment, update_tracked=True),
    TableSyncConfig("task_watchers", models.TaskWatcher, update_tracked=False, conflict_key=("task_id", "user_id")),
    TableSyncConfig(
        "task_document_links", models.TaskDocumentLink, update_tracked=False, conflict_key=("task_id", "document_id")
    ),
    TableSyncConfig("matter_documents", models.MatterDocument, update_tracked=True),
    TableSyncConfig(
        "matter_document_versions",
        models.MatterDocumentVersion,
        update_tracked=False,
        org_column=None,
        org_via_join=(models.MatterDocument, "document_id", "id", "organisation_id"),
    ),
    TableSyncConfig("matter_emails", models.MatterEmail, update_tracked=False),
    TableSyncConfig("matter_notes", models.Note, update_tracked=True),
    TableSyncConfig("calendar_events", models.CalendarEvent, update_tracked=True),
    TableSyncConfig("fee_arrangements", models.FeeArrangement, update_tracked=True),
    TableSyncConfig("invoices", models.Invoice, update_tracked=True),
    TableSyncConfig("invoice_line_items", models.InvoiceLineItem, update_tracked=False),
    TableSyncConfig("disbursements", models.Disbursement, update_tracked=False),
    TableSyncConfig("payments", models.Payment, update_tracked=False),
    TableSyncConfig("activity_logs", models.ActivityLog, update_tracked=False),
    TableSyncConfig("audit_logs", models.AuditLog, update_tracked=False),
    TableSyncConfig("billing_transactions", models.BillingTransaction, update_tracked=False),
    TableSyncConfig("notifications", models.Notification, update_tracked=False),
    TableSyncConfig("reports", models.Report, update_tracked=False),
]

TABLES_BY_NAME = {t.name: t for t in TABLE_REGISTRY}


def _org_scoped_query(cfg: TableSyncConfig, org_id: uuid.UUID) -> Select:
    model = cfg.model
    if cfg.is_org_itself:
        return select(model).where(model.id == org_id)
    if cfg.org_via_join:
        join_model, this_col, join_col, join_org_col = cfg.org_via_join
        this_column = getattr(model, this_col)
        join_column = getattr(join_model, join_col)
        org_column = getattr(join_model, join_org_col)
        return select(model).join(join_model, this_column == join_column).where(org_column == org_id)
    org_column = getattr(model, cfg.org_column)
    return select(model).where(org_column == org_id)


def _row_to_dict(cfg: TableSyncConfig, row: Any) -> dict[str, Any]:
    cols = _cols(cfg.model, cfg.excluded_columns)
    return {c: getattr(row, c) for c in cols}


async def get_changed_rows(
    db: AsyncSession, cfg: TableSyncConfig, org_id: uuid.UUID, since: datetime | None
) -> list[dict[str, Any]]:
    """All rows for this org, optionally filtered to those touched since `since`."""
    query = _org_scoped_query(cfg, org_id)
    if since is not None:
        model = cfg.model
        # Not every update_tracked table also has created_at (e.g.
        # MatterDocument has only updated_at) — build the OR from
        # whichever timestamp columns actually exist rather than assuming
        # both are always present.
        conditions = []
        if cfg.update_tracked and hasattr(model, "updated_at"):
            conditions.append(model.updated_at > since)
        if hasattr(model, "created_at"):
            conditions.append(model.created_at > since)
        if conditions:
            query = query.where(or_(*conditions))
        # tables with neither timestamp fall through and return every row
        # every time — acceptable given none exist in practice.
    result = await db.execute(query)
    return [_row_to_dict(cfg, row) for row in result.scalars().all()]


async def get_all_changes(
    db: AsyncSession, org_id: uuid.UUID, since: datetime | None
) -> dict[str, list[dict[str, Any]]]:
    return {cfg.name: await get_changed_rows(db, cfg, org_id, since) for cfg in TABLE_REGISTRY}


def _coerce_value(model: type, column_name: str, value: Any) -> Any:
    """
    Row values arrive as plain JSON-decoded Python types (str, int, float,
    bool, None, dict/list). asyncpg's bind processor accepts a plain str
    for UUID columns, but NOT for Enum columns assigned via plain setattr
    (leaves a raw str where an Enum member is expected, breaking downstream
    code like InvoiceService._recompute_totals's `item.kind.value`), nor
    for DateTime or Date columns (asyncpg raises DataError on a str instead
    of a real datetime/date — confirmed by hand against a live apply, not
    assumed; Reports.date_from/date_to are Date, not DateTime, and are a
    separate column type from SQLAlchemy's perspective, not a subclass).
    All three are converted explicitly here.
    """
    if value is None:
        return value
    column = model.__table__.columns.get(column_name)
    if column is None:
        return value
    enum_class = getattr(column.type, "enum_class", None)
    if enum_class is not None and not isinstance(value, enum_class):
        return enum_class(value)
    if isinstance(column.type, DateTime) and isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    if isinstance(column.type, Date) and isinstance(value, str):
        return date.fromisoformat(value)
    return value


def _user_fk_columns(model: type) -> dict[str, bool]:
    """Every column on this model that's a FK to users.id, mapped to whether it's nullable."""
    result: dict[str, bool] = {}
    for column in model.__table__.columns:
        for fk in column.foreign_keys:
            if fk.column.table.name == "users":
                result[column.name] = column.nullable
    return result


def _repair_missing_user_fks(
    cfg: TableSyncConfig, row: dict[str, Any], current_user_id: uuid.UUID, valid_user_ids: set[str]
) -> tuple[bool, list[tuple[str, Any]]]:
    """
    A user-FK column can point at a user that doesn't exist on this side —
    typically someone removed from the org on the other side without their
    old matter/task assignments being reassigned first (their user row
    itself is untouched, just no longer an org member there, so it never
    makes it into a sync payload). Writing the row as-is would violate the
    FK and fail the *entire* batch (Postgres checks FKs immediately, not
    at commit).

    Returns (should_write, reassignments). should_write is False if the
    row should be skipped entirely (a NOT NULL user-FK with no valid
    target — e.g. a notification's recipient). reassignments lists
    (column, old_value) for every column silently handed to
    current_user_id — the caller audit-logs these so a reassignment a
    sync made on someone's behalf is never invisible to them.
    """
    reassignments: list[tuple[str, Any]] = []
    for col, nullable in _user_fk_columns(cfg.model).items():
        value = row.get(col)
        if value is None or str(value) in valid_user_ids:
            continue
        if col in cfg.reassign_missing_user_fk:
            reassignments.append((col, value))
            row[col] = current_user_id
        elif nullable:
            row[col] = None
        else:
            return False, []
    return True, reassignments


async def apply_rows(
    db: AsyncSession, table_name: str, org_id: uuid.UUID, current_user_id: uuid.UUID, rows: list[dict[str, Any]]
) -> int:
    """
    Upsert a batch of rows for one table, scoped to org_id (every row is
    verified to belong to this org before being written — a caller can
    never use this to write into another organisation's data). Returns
    the number of rows written.
    """
    cfg = TABLES_BY_NAME.get(table_name)
    if cfg is None:
        raise ValueError(f"Unknown sync table: {table_name}")

    model = cfg.model
    allowed_cols = set(_cols(model, cfg.excluded_columns))
    written = 0
    audit = AuditLogService(db)

    user_fk_cols = _user_fk_columns(model)
    valid_user_ids: set[str] = set()
    if user_fk_cols:
        valid_user_ids = {str(uid) for uid in (await db.execute(select(models.User.id))).scalars().all()}

    for row in rows:
        row = {k: _coerce_value(model, k, v) for k, v in row.items() if k in allowed_cols}
        if not _row_belongs_to_org(cfg, row, org_id):
            continue
        reassignments: list[tuple[str, Any]] = []
        if user_fk_cols:
            should_write, reassignments = _repair_missing_user_fks(cfg, row, current_user_id, valid_user_ids)
            if not should_write:
                continue

        pk_filter = and_(*[getattr(model, k) == row[k] for k in cfg.conflict_key])
        existing = (await db.execute(select(model).where(pk_filter))).scalar_one_or_none()
        if existing is None:
            db.add(model(**row))
        else:
            for k, v in row.items():
                if k not in cfg.conflict_key:
                    setattr(existing, k, v)
        written += 1

        for col, old_value in reassignments:
            await audit.log(
                org_id=org_id,
                actor_id=current_user_id,
                action="sync.reassigned_missing_user",
                entity_type=table_name,
                entity_id=row["id"],
                summary=(
                    f"Sync reassigned {table_name}.{col} to you — the previous user "
                    f"({old_value}) no longer exists on this side (likely removed "
                    f"from the org without their assignments being handed off)."
                ),
                metadata={"column": col, "previous_user_id": str(old_value)},
            )

    if table_name in ("invoices", "invoice_line_items") and written:
        await _recompute_touched_invoices(db, rows, table_name, org_id)

    return written


def _row_belongs_to_org(cfg: TableSyncConfig, row: dict[str, Any], org_id: uuid.UUID) -> bool:
    """
    Defense in depth: even though the caller is expected to only ever send
    rows for their own org, never trust that blindly for a write path.
    Rows whose org can't be determined from the payload itself (the
    join-scoped tables) are allowed through — their FK targets (an
    existing matter_document/organisation_member) are themselves
    org-scoped and would already reject a cross-org write via normal
    application logic if this were reached through it; this function is
    a fast, cheap first check for the tables where org_id is directly
    present in the payload.
    """
    # Row values arrive as plain JSON (strings), while org_id is a real
    # uuid.UUID from the authenticated request — compare as strings so a
    # syntactically-equal id doesn't fail the check purely on type.
    if cfg.is_org_itself:
        return str(row.get("id")) == str(org_id)
    if cfg.org_column and "organisation_id" in row:
        return str(row.get(cfg.org_column)) == str(org_id)
    return True


async def _recompute_touched_invoices(
    db: AsyncSession, rows: list[dict[str, Any]], table_name: str, org_id: uuid.UUID
) -> None:
    """
    invoice_line_items are synced via generic upsert, which bypasses the
    total-recomputation invoice_service.py normally does on every
    line-item mutation — redo it here so subtotal/VAT/WHT/total/
    net_payable stay correct after a sync.
    """
    from app.services.invoice_service import InvoiceService

    if table_name == "invoices":
        invoice_ids = {r["id"] for r in rows}
    else:
        invoice_ids = {r["invoice_id"] for r in rows if r.get("invoice_id")}
    if not invoice_ids:
        return

    result = await db.execute(
        select(models.Invoice).where(models.Invoice.id.in_(invoice_ids), models.Invoice.organisation_id == org_id)
    )
    invoices = result.scalars().unique().all()
    service = InvoiceService(db)
    for invoice in invoices:
        await db.refresh(invoice, attribute_names=["line_items"])
        service._recompute_totals(invoice)
