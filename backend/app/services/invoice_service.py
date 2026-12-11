# backend/app/services/invoice_service.py
"""
InvoiceService — draft creation, line-item CRUD, issue/void/mark-served,
totals recomputation, and PDF rendering.

One invoice can cover zero, one, or several matters: there is deliberately
no Invoice.matter_id column. "Which matters does this invoice cover" is
derived from the distinct, non-null InvoiceLineItem.matter_id values —
see _distinct_matter_ids below.
"""

import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO

from fastapi import HTTPException, status
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import Numeric, cast, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from xhtml2pdf import pisa

from app.models.client import Client
from app.models.disbursement import Disbursement
from app.models.fee_arrangement import FeeArrangement
from app.models.invoice import Invoice, InvoiceStatus
from app.models.invoice_line_item import InvoiceLineItem, LineItemKind
from app.models.matter import Matter
from app.models.organisation import Organisation
from app.models.payment import Payment
from app.models.user import User
from app.schemas.invoice import InvoiceCreate, InvoiceLineItemCreate, InvoiceLineItemUpdate, UpdateInvoiceRequest
from app.services import tax_engine
from app.services.activity_service import ActivityService
from app.services.audit_log_service import AuditLogService

# [VERIFY with counsel — commonly cited as LPA Cap L11 LFN 2004 s.16,
# unconfirmed]. Purely informational date math — no enforcement, no gating.
BILL_OF_CHARGES_WAITING_PERIOD_DAYS = 30


def _distinct_matter_ids(invoice: Invoice) -> list[uuid.UUID]:
    seen: dict[uuid.UUID, None] = {}
    for item in invoice.line_items:
        if item.matter_id is not None and item.matter_id not in seen:
            seen[item.matter_id] = None
    return list(seen.keys())


def eligible_to_sue_date(invoice: Invoice) -> date | None:
    if not invoice.is_bill_of_charges or invoice.served_at is None:
        return None
    return (invoice.served_at + timedelta(days=BILL_OF_CHARGES_WAITING_PERIOD_DAYS)).date()


def _format_kobo(kobo: int, currency: str = "NGN") -> str:
    # Currency code prefix, not a symbol — avoids Naira-glyph rendering
    # issues in xhtml2pdf's base fonts (confirmed: reportlab's built-in
    # Helvetica has no glyph for U+20A6).
    return f"{currency} {kobo / 100:,.2f}"


# ── Invoice PDF helpers ─────────────────────────────────────────────────

DEFAULT_ACCENT = "#1f3a5f"  # deep navy, used when the firm sets no brand colour

_STATUS_LABELS = {
    InvoiceStatus.draft: ("DRAFT", "#8a9099"),
    InvoiceStatus.sent: ("ISSUED", "#2f6fb0"),
    InvoiceStatus.part_paid: ("PART PAID", "#b7791f"),
    InvoiceStatus.paid: ("PAID", "#2f855a"),
    InvoiceStatus.overdue: ("OVERDUE", "#c53030"),
    InvoiceStatus.void: ("VOID", "#5f6670"),
    InvoiceStatus.written_off: ("WRITTEN OFF", "#5f6670"),
}

# Image slots on the invoice, in points (A4 is 595pt wide).
_LOGO_MAX_W = 170
_LOGO_MAX_H = 64
_LETTERHEAD_W = 595
_LETTERHEAD_MAX_H = 190
_LOGO_MAX_BYTES = 5 * 1024 * 1024  # matches the logo upload limit


def _mix(hex_color: str, other: str, weight: float) -> str:
    """Blend hex_color toward other by weight (0..1)."""
    a = [int(hex_color[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * weight):02x}" for x, y in zip(a, b))


def _accent_palette(brand_color: str | None) -> dict[str, str]:
    base = brand_color if brand_color and len(brand_color) == 7 and brand_color.startswith("#") else DEFAULT_ACCENT
    try:
        _mix(base, "#ffffff", 0)
    except ValueError:
        base = DEFAULT_ACCENT
    # Very light accents (e.g. yellow) would make white header text unreadable.
    r, g, b = (int(base[i : i + 2], 16) for i in (1, 3, 5))
    if 0.299 * r + 0.587 * g + 0.114 * b > 170:
        base = _mix(base, "#000000", 0.45)
    return {
        "base": base,
        "tint": _mix(base, "#ffffff", 0.93),
        "soft": _mix(base, "#ffffff", 0.84),
        "line": _mix(base, "#ffffff", 0.6),
    }


def _money(kobo: int, currency: str = "NGN") -> str:
    # The invoice embeds Carlito, which has the Naira glyph, so NGN prints as ₦.
    if currency == "NGN":
        sign = "-" if kobo < 0 else ""
        return f"{sign}\u20a6{abs(kobo) / 100:,.2f}"
    return _format_kobo(kobo, currency)


def _fmt_date(value: date | datetime | None) -> str | None:
    if value is None:
        return None
    return f"{value.day} {value.strftime('%b %Y')}"


def _fmt_rate(rate: Decimal) -> str:
    return f"{(rate * 100).normalize():f}%"


def _fmt_qty(quantity) -> str:
    q = Decimal(str(quantity))
    return f"{q:,.0f}" if q == q.to_integral_value() else f"{q.normalize():f}"


async def _load_image(url: str | None, max_w: float, max_h: float) -> dict | None:
    """Fetch a firm branding image (logo or letterhead) and size it to fit
    max_w x max_h points, keeping its aspect ratio. Embedded as a data URI so
    xhtml2pdf never fetches remotely. Any failure returns None and the
    invoice falls back to its text header."""
    if not url or not url.startswith("https://"):
        return None
    try:
        import base64

        import httpx
        from PIL import Image

        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as http:
            resp = await http.get(url)
        if resp.status_code != 200 or len(resp.content) > _LOGO_MAX_BYTES:
            return None
        with Image.open(BytesIO(resp.content)) as img:
            w, h = img.size
            fmt = (img.format or "PNG").lower()
        if fmt not in ("png", "jpeg", "gif") or not w or not h:
            return None
        scale = min(max_w / w, max_h / h)
        return {
            "src": f"data:image/{fmt};base64,{base64.b64encode(resp.content).decode()}",
            "width": max(1, round(w * scale)),
            "height": max(1, round(h * scale)),
        }
    except Exception:  # noqa: BLE001 — a broken logo must never break the invoice
        return None


def build_invoice_html(
    jinja_env: Environment,
    invoice: Invoice,
    organisation: Organisation,
    client: Client,
    matters: list[Matter],
    logo: dict | None = None,
    letterhead: dict | None = None,
) -> str:
    """Render the invoice template to HTML. Pure (no DB/network) so the
    layout can be previewed and tested with plain objects."""
    currency = invoice.currency
    multi_matter = len(matters) > 1
    matter_by_id = {m.id: m for m in matters}

    kind_labels = {
        LineItemKind.professional_fee: None,
        LineItemKind.disbursement: "Disbursement",
        LineItemKind.expense: "Expense",
    }
    line_items = []
    for item in invoice.line_items:
        sub_parts = []
        label = kind_labels.get(item.kind)
        if label:
            sub_parts.append(label)
        if multi_matter and item.matter_id in matter_by_id:
            sub_parts.append(matter_by_id[item.matter_id].title)
        line_items.append(
            {
                "description": item.description,
                "sub": "  ·  ".join(sub_parts) or None,
                "quantity_display": _fmt_qty(item.quantity),
                "unit_amount_display": _money(item.unit_amount_kobo, currency),
                "amount_display": _money(item.amount_kobo, currency),
            }
        )

    balance_due_kobo = invoice.net_payable_kobo - invoice.amount_paid_kobo
    totals = {
        "subtotal_display": _money(invoice.subtotal_kobo, currency),
        "disbursements_display": _money(invoice.disbursements_kobo, currency),
        "vat_display": _money(invoice.vat_kobo, currency),
        "total_display": _money(invoice.total_kobo, currency),
        "wht_display": _money(invoice.wht_kobo, currency),
        "net_payable_display": _money(invoice.net_payable_kobo, currency),
        "amount_paid_display": _money(invoice.amount_paid_kobo, currency),
        "balance_due_display": _money(balance_due_kobo, currency),
        "has_disbursements": invoice.disbursements_kobo != 0,
        "has_wht": invoice.wht_kobo != 0,
        "has_payments": invoice.amount_paid_kobo != 0,
    }

    status_label, status_color = _STATUS_LABELS.get(invoice.status, (invoice.status.value.upper(), "#8a9099"))

    payment = None
    if organisation.bank_account_number or organisation.bank_name:
        payment = {
            "bank_name": organisation.bank_name,
            "account_name": organisation.bank_account_name or organisation.name,
            "account_number": organisation.bank_account_number,
        }

    template = jinja_env.get_template("invoice.html")
    return template.render(
        organisation=organisation,
        client=client,
        client_address=client.billing_address or client.address,
        invoice={
            "number": invoice.number,
            "status_label": status_label,
            "issue_date_display": _fmt_date(invoice.issue_date),
            "due_date_display": _fmt_date(invoice.due_date),
            "currency": currency,
            "vat_enabled": invoice.vat_enabled,
            "wht_enabled": invoice.wht_enabled,
            "notes": invoice.notes,
            "is_bill_of_charges": invoice.is_bill_of_charges,
            "served_at_display": _fmt_date(invoice.served_at),
        },
        status_color=status_color,
        matters=[{"title": m.title, "reference": m.reference_no} for m in matters],
        line_items=line_items,
        totals=totals,
        rates={"vat": _fmt_rate(tax_engine.VAT_RATE), "wht": _fmt_rate(tax_engine.WHT_RATE_PROFESSIONAL_FEES)},
        payment=payment,
        terms=organisation.invoice_terms,
        accent=_accent_palette(organisation.brand_color),
        logo=logo,
        letterhead=letterhead,
    )


def _format_naira(kobo: int, currency: str = "NGN") -> str:
    amount = f"{kobo / 100:,.2f}"
    return f"₦{amount}" if currency == "NGN" else f"{currency} {amount}"


class InvoiceService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.activity = ActivityService(db)
        self.audit = AuditLogService(db)
        template_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "templates"))
        self.template_dir = template_dir
        self.jinja_env = Environment(loader=FileSystemLoader(template_dir), autoescape=select_autoescape(["html"]))

    # ── Helpers ───────────────────────────────────────────────────────────

    async def _get_invoice(self, invoice_id: uuid.UUID, org_id: uuid.UUID) -> Invoice:
        result = await self.db.execute(
            select(Invoice)
            .options(selectinload(Invoice.line_items))
            .where(Invoice.id == invoice_id, Invoice.organisation_id == org_id)
        )
        invoice = result.scalar_one_or_none()
        if not invoice:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
        return invoice

    async def _validate_client(self, client_id: uuid.UUID, org_id: uuid.UUID) -> Client:
        result = await self.db.execute(select(Client).where(Client.id == client_id, Client.organisation_id == org_id))
        client = result.scalar_one_or_none()
        if not client:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client not found")
        return client

    async def _validate_matter(
        self, matter_id: uuid.UUID, org_id: uuid.UUID, client_id: uuid.UUID | None = None
    ) -> Matter:
        result = await self.db.execute(select(Matter).where(Matter.id == matter_id, Matter.organisation_id == org_id))
        matter = result.scalar_one_or_none()
        if not matter:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Matter not found")
        # An invoice bills one client, so every matter on it must be that client's.
        if client_id is not None and matter.client_id != client_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Matter belongs to a different client than this invoice",
            )
        return matter

    async def _validate_fee_arrangement(
        self, fee_arrangement_id: uuid.UUID, matter_id: uuid.UUID | None, org_id: uuid.UUID
    ) -> FeeArrangement:
        result = await self.db.execute(
            select(FeeArrangement).where(
                FeeArrangement.id == fee_arrangement_id, FeeArrangement.organisation_id == org_id
            )
        )
        arrangement = result.scalar_one_or_none()
        if not arrangement:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fee arrangement not found")
        if matter_id is not None and arrangement.matter_id != matter_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Fee arrangement does not belong to the given matter",
            )
        return arrangement

    async def _month_to_date_total_kobo(self, client_id: uuid.UUID, org_id: uuid.UUID, before: date) -> int:
        month_start = before.replace(day=1)
        result = await self.db.execute(
            select(func.coalesce(func.sum(Invoice.total_kobo), 0)).where(
                Invoice.client_id == client_id,
                Invoice.organisation_id == org_id,
                Invoice.status.notin_([InvoiceStatus.draft, InvoiceStatus.void]),
                Invoice.issue_date >= month_start,
                Invoice.issue_date < before,
            )
        )
        return result.scalar_one()

    def _recompute_totals(
        self, invoice: Invoice, vat_override: int | None = None, wht_override: int | None = None
    ) -> None:
        line_item_inputs = [
            tax_engine.LineItemInput(
                kind=item.kind.value,
                amount_kobo=item.amount_kobo,
                is_vatable=item.is_vatable,
                is_wht_applicable=item.is_wht_applicable,
            )
            for item in invoice.line_items
        ]
        totals = tax_engine.compute_invoice_totals(line_item_inputs, wht_applicable=invoice.wht_enabled)

        invoice.subtotal_kobo = totals.subtotal_kobo
        invoice.disbursements_kobo = totals.disbursements_kobo

        invoice.vat_kobo = vat_override if vat_override is not None else (totals.vat_kobo if invoice.vat_enabled else 0)
        invoice.wht_kobo = wht_override if wht_override is not None else totals.wht_kobo

        invoice.total_kobo = invoice.subtotal_kobo + invoice.disbursements_kobo + invoice.vat_kobo
        invoice.net_payable_kobo = invoice.total_kobo - invoice.wht_kobo

    async def _build_line_item(
        self, org_id: uuid.UUID, invoice_id: uuid.UUID, data: InvoiceLineItemCreate, client_id: uuid.UUID
    ) -> InvoiceLineItem:
        matter_id = data.matter_id
        fee_arrangement_id = data.fee_arrangement_id
        kind = data.kind
        description = data.description.strip()
        unit_amount_kobo = data.unit_amount_kobo
        quantity = data.quantity
        is_vatable = data.is_vatable
        is_wht_applicable = data.is_wht_applicable
        disbursement: Disbursement | None = None

        if data.disbursement_id is not None:
            result = await self.db.execute(
                select(Disbursement).where(
                    Disbursement.id == data.disbursement_id, Disbursement.organisation_id == org_id
                )
            )
            disbursement = result.scalar_one_or_none()
            if not disbursement:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disbursement not found")
            if disbursement.invoiced:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Disbursement has already been invoiced",
                )
            matter_id = disbursement.matter_id
            kind = LineItemKind.disbursement
            description = disbursement.description
            unit_amount_kobo = disbursement.amount_kobo
            quantity = Decimal("1")
            is_vatable = disbursement.type.value == "recharge"
            is_wht_applicable = False

        if matter_id is not None:
            await self._validate_matter(matter_id, org_id, client_id)
        if fee_arrangement_id is not None:
            await self._validate_fee_arrangement(fee_arrangement_id, matter_id, org_id)

        amount_kobo = data.amount_kobo
        if amount_kobo is None:
            amount_kobo = int(quantity * unit_amount_kobo)

        line_item = InvoiceLineItem(
            id=uuid.uuid4(),
            organisation_id=org_id,
            invoice_id=invoice_id,
            matter_id=matter_id,
            fee_arrangement_id=fee_arrangement_id,
            kind=kind,
            description=description,
            quantity=quantity,
            unit_amount_kobo=unit_amount_kobo,
            amount_kobo=amount_kobo,
            is_vatable=is_vatable,
            is_wht_applicable=is_wht_applicable,
            notes=data.notes,
        )
        self.db.add(line_item)

        if disbursement is not None:
            # Flush so line_item.id exists in the DB before the disbursement's
            # FK update references it — no ORM relationship links the two, so
            # the unit of work can't infer insert-before-update ordering here.
            await self.db.flush()
            disbursement.invoiced = True
            disbursement.invoice_line_item_id = line_item.id

        return line_item

    # ── Create ────────────────────────────────────────────────────────────

    async def _get_by_idempotency_key(self, org_id: uuid.UUID, key: str) -> Invoice | None:
        result = await self.db.execute(
            select(Invoice)
            .options(selectinload(Invoice.line_items))
            .where(Invoice.organisation_id == org_id, Invoice.idempotency_key == key)
        )
        return result.scalar_one_or_none()

    async def create_invoice(self, org_id: uuid.UUID, user_id: uuid.UUID, data: InvoiceCreate) -> Invoice:
        # Checked first so a retried request (e.g. after the response looked
        # like it failed) returns the original draft instead of a duplicate.
        if data.idempotency_key:
            existing = await self._get_by_idempotency_key(org_id, data.idempotency_key)
            if existing:
                return existing

        client = await self._validate_client(data.client_id, org_id)
        issue_date = data.issue_date or date.today()
        # Default to net-30 when omitted so the overdue sweep (below) can
        # ever flag this invoice — it explicitly skips NULL due dates.
        due_date = data.due_date or (issue_date + timedelta(days=30))

        wht_enabled = data.wht_enabled
        if wht_enabled is None:
            month_to_date = await self._month_to_date_total_kobo(data.client_id, org_id, issue_date)
            wht_enabled = tax_engine.wht_applies(client.client_type, month_to_date)

        invoice = Invoice(
            id=uuid.uuid4(),
            organisation_id=org_id,
            client_id=data.client_id,
            idempotency_key=data.idempotency_key,
            number=None,
            status=InvoiceStatus.draft,
            issue_date=issue_date,
            due_date=due_date,
            currency=data.currency,
            vat_enabled=data.vat_enabled,
            wht_enabled=wht_enabled,
            is_bill_of_charges=data.is_bill_of_charges,
            notes=data.notes,
            created_by=user_id,
        )
        invoice.line_items = []
        self.db.add(invoice)
        await self.db.flush()

        for line_item_data in data.line_items:
            await self._build_line_item(org_id, invoice.id, line_item_data, data.client_id)

        await self.db.flush()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        self._recompute_totals(invoice)
        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            if data.idempotency_key:
                existing = await self._get_by_idempotency_key(org_id, data.idempotency_key)
                if existing:
                    return existing
            raise
        await self.db.refresh(invoice, attribute_names=["line_items"])
        return invoice

    # ── List / Get ────────────────────────────────────────────────────────

    async def list_invoices(
        self,
        org_id: uuid.UUID,
        matter_id: uuid.UUID | None = None,
        client_id: uuid.UUID | None = None,
        invoice_status: InvoiceStatus | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[Invoice], int]:
        query = select(Invoice).where(Invoice.organisation_id == org_id)
        if client_id is not None:
            query = query.where(Invoice.client_id == client_id)
        if invoice_status is not None:
            query = query.where(Invoice.status == invoice_status)
        if matter_id is not None:
            query = query.where(
                Invoice.id.in_(select(InvoiceLineItem.invoice_id).where(InvoiceLineItem.matter_id == matter_id))
            )

        count_query = select(func.count()).select_from(query.subquery())
        total = (await self.db.execute(count_query)).scalar_one()

        query = (
            query.options(selectinload(Invoice.line_items))
            .order_by(Invoice.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all()), total

    async def get_invoice(self, invoice_id: uuid.UUID, org_id: uuid.UUID) -> Invoice:
        return await self._get_invoice(invoice_id, org_id)

    # ── Dashboard summary ────────────────────────────────────────────────

    _OUTSTANDING_STATUSES = (InvoiceStatus.sent, InvoiceStatus.part_paid, InvoiceStatus.overdue)

    @staticmethod
    def _period_start(period: str) -> datetime:
        """UTC start-of-period boundary for "month" | "quarter" | "year"."""
        today = date.today()
        if period == "year":
            start_date = date(today.year, 1, 1)
        elif period == "quarter":
            quarter_start_month = ((today.month - 1) // 3) * 3 + 1
            start_date = date(today.year, quarter_start_month, 1)
        else:
            start_date = date(today.year, today.month, 1)
        return datetime(start_date.year, start_date.month, start_date.day, tzinfo=timezone.utc)

    async def get_dashboard_summary(
        self, org_id: uuid.UUID, paid_period: str = "month", fees_period: str = "month"
    ) -> dict:
        balance_expr = Invoice.net_payable_kobo - Invoice.amount_paid_kobo

        status_rows = await self.db.execute(
            select(Invoice.status, func.count()).where(Invoice.organisation_id == org_id).group_by(Invoice.status)
        )
        status_counts = {row[0].value: row[1] for row in status_rows.all()}

        outstanding_kobo = (
            await self.db.execute(
                select(func.coalesce(func.sum(balance_expr), 0)).where(
                    Invoice.organisation_id == org_id,
                    Invoice.status.in_(self._OUTSTANDING_STATUSES),
                )
            )
        ).scalar_one()

        overdue_kobo = (
            await self.db.execute(
                select(func.coalesce(func.sum(balance_expr), 0)).where(
                    Invoice.organisation_id == org_id, Invoice.status == InvoiceStatus.overdue
                )
            )
        ).scalar_one()

        expected_kobo = (
            await self.db.execute(
                select(func.coalesce(func.sum(Invoice.net_payable_kobo), 0)).where(
                    Invoice.organisation_id == org_id, Invoice.status == InvoiceStatus.draft
                )
            )
        ).scalar_one()

        paid_period_start = self._period_start(paid_period)
        paid_period_kobo = (
            await self.db.execute(
                select(func.coalesce(func.sum(Payment.amount_kobo), 0)).where(
                    Payment.organisation_id == org_id, Payment.paid_at >= paid_period_start
                )
            )
        ).scalar_one()

        fees_period_start = self._period_start(fees_period)
        professional_fees_expected_kobo, professional_fees_received_kobo = await self._get_professional_fee_income(
            org_id, fees_period_start
        )

        attention_rows = await self.db.execute(
            select(Invoice)
            .where(
                Invoice.organisation_id == org_id,
                Invoice.status.in_(self._OUTSTANDING_STATUSES),
            )
            .order_by(
                (Invoice.status == InvoiceStatus.overdue).desc(),
                Invoice.due_date.asc().nulls_last(),
                balance_expr.desc(),
            )
            .limit(10)
        )

        return {
            "outstanding_kobo": outstanding_kobo,
            "overdue_kobo": overdue_kobo,
            "expected_kobo": expected_kobo,
            "paid_period_kobo": paid_period_kobo,
            "professional_fees_expected_kobo": professional_fees_expected_kobo,
            "professional_fees_received_kobo": professional_fees_received_kobo,
            "status_counts": status_counts,
            "attention_items": list(attention_rows.scalars().all()),
        }

    async def _get_professional_fee_income(self, org_id: uuid.UUID, period_start: datetime) -> tuple[int, int]:
        """Professional-fee-only income since `period_start`: (expected, received).

        "Expected" is the professional_fee portion of everything billed
        since period_start (drafts included, void/written-off excluded —
        those will never be collected). "Received" can't just sum Payment
        rows, since a payment is recorded against a whole invoice that may
        mix professional fees with disbursements/expenses — so each payment
        is prorated by that invoice's professional-fee share.
        """
        period_start_date = period_start.date()
        excluded_statuses = (InvoiceStatus.void, InvoiceStatus.written_off)

        expected_kobo = (
            await self.db.execute(
                select(func.coalesce(func.sum(InvoiceLineItem.amount_kobo), 0))
                .join(Invoice, InvoiceLineItem.invoice_id == Invoice.id)
                .where(
                    Invoice.organisation_id == org_id,
                    Invoice.issue_date >= period_start_date,
                    Invoice.status.notin_(excluded_statuses),
                    InvoiceLineItem.kind == LineItemKind.professional_fee,
                )
            )
        ).scalar_one()

        fee_subtotal_subq = (
            select(
                InvoiceLineItem.invoice_id.label("invoice_id"),
                func.sum(InvoiceLineItem.amount_kobo).label("fee_subtotal_kobo"),
            )
            .where(InvoiceLineItem.kind == LineItemKind.professional_fee)
            .group_by(InvoiceLineItem.invoice_id)
            .subquery()
        )
        # net_payable_kobo, not total_kobo, is what a Payment is actually
        # collected against (see balance_expr above) — using it here means a
        # fully-paid, 100%-fee invoice resolves to received == fee_subtotal
        # exactly, regardless of that invoice's VAT/WHT specifics.
        fee_share_expr = cast(fee_subtotal_subq.c.fee_subtotal_kobo, Numeric) / func.nullif(Invoice.net_payable_kobo, 0)
        received_raw = (
            await self.db.execute(
                select(func.coalesce(func.sum(Payment.amount_kobo * fee_share_expr), 0))
                .select_from(Payment)
                .join(Invoice, Payment.invoice_id == Invoice.id)
                .join(fee_subtotal_subq, fee_subtotal_subq.c.invoice_id == Invoice.id)
                .where(
                    Invoice.organisation_id == org_id,
                    Payment.paid_at >= period_start,
                    Invoice.status.notin_(excluded_statuses),
                )
            )
        ).scalar_one()

        return expected_kobo, int(round(received_raw or 0))

    # ── Line items ────────────────────────────────────────────────────────

    async def add_line_item(self, invoice_id: uuid.UUID, org_id: uuid.UUID, data: InvoiceLineItemCreate) -> Invoice:
        invoice = await self._get_invoice(invoice_id, org_id)
        if invoice.status != InvoiceStatus.draft:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cannot add line items to an invoice that is not a draft",
            )
        await self._build_line_item(org_id, invoice.id, data, invoice.client_id)
        await self.db.flush()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        self._recompute_totals(invoice)
        await self.db.commit()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        return invoice

    async def update_line_item(
        self,
        invoice_id: uuid.UUID,
        line_item_id: uuid.UUID,
        org_id: uuid.UUID,
        data: InvoiceLineItemUpdate,
    ) -> Invoice:
        invoice = await self._get_invoice(invoice_id, org_id)
        if invoice.status != InvoiceStatus.draft:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cannot edit line items on an invoice that is not a draft",
            )
        line_item = next((li for li in invoice.line_items if li.id == line_item_id), None)
        if not line_item:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Line item not found")

        update_data = data.model_dump(exclude_unset=True)
        if "matter_id" in update_data and update_data["matter_id"] is not None:
            await self._validate_matter(update_data["matter_id"], org_id, invoice.client_id)
        if "fee_arrangement_id" in update_data and update_data["fee_arrangement_id"] is not None:
            effective_matter_id = update_data.get("matter_id", line_item.matter_id)
            await self._validate_fee_arrangement(update_data["fee_arrangement_id"], effective_matter_id, org_id)

        for field, value in update_data.items():
            if field == "description" and isinstance(value, str):
                value = value.strip()
            setattr(line_item, field, value)

        # Recompute amount_kobo if quantity/unit_amount changed and amount
        # wasn't explicitly supplied in this same request.
        if ("quantity" in update_data or "unit_amount_kobo" in update_data) and "amount_kobo" not in update_data:
            line_item.amount_kobo = int(line_item.quantity * line_item.unit_amount_kobo)

        self._recompute_totals(invoice)
        await self.db.commit()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        return invoice

    async def delete_line_item(self, invoice_id: uuid.UUID, line_item_id: uuid.UUID, org_id: uuid.UUID) -> Invoice:
        invoice = await self._get_invoice(invoice_id, org_id)
        if invoice.status != InvoiceStatus.draft:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cannot remove line items from an invoice that is not a draft",
            )
        line_item = next((li for li in invoice.line_items if li.id == line_item_id), None)
        if not line_item:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Line item not found")

        await self.db.delete(line_item)
        await self.db.flush()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        self._recompute_totals(invoice)
        await self.db.commit()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        return invoice

    # ── Update (draft-only) ───────────────────────────────────────────────

    async def update_invoice(self, invoice_id: uuid.UUID, org_id: uuid.UUID, data: UpdateInvoiceRequest) -> Invoice:
        invoice = await self._get_invoice(invoice_id, org_id)
        if invoice.status != InvoiceStatus.draft:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Only draft invoices can be edited",
            )
        update_data = data.model_dump(exclude_unset=True)

        if "client_id" in update_data:
            await self._validate_client(update_data["client_id"], org_id)

        vat_override = update_data.pop("vat_kobo", None)
        wht_override = update_data.pop("wht_kobo", None)
        tax_fields_touched = bool(
            {"vat_enabled", "wht_enabled"} & update_data.keys() or vat_override is not None or wht_override is not None
        )

        for field, value in update_data.items():
            setattr(invoice, field, value)

        if tax_fields_touched:
            self._recompute_totals(invoice, vat_override=vat_override, wht_override=wht_override)

        await self.db.commit()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        return invoice

    # ── Issue ─────────────────────────────────────────────────────────────

    async def issue_invoice(self, invoice_id: uuid.UUID, org_id: uuid.UUID, actor_id: uuid.UUID) -> Invoice:
        invoice = await self._get_invoice(invoice_id, org_id)
        if invoice.status != InvoiceStatus.draft:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invoice is not a draft")
        if not invoice.line_items:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot issue an invoice with no line items"
            )

        # Lock the Organisation row purely as a serialization point so two
        # concurrent issue_invoice() calls for the same org can't both
        # count the same existing number and produce a duplicate.
        await self.db.execute(select(Organisation).where(Organisation.id == org_id).with_for_update())

        year = datetime.now(timezone.utc).year
        count = (
            await self.db.execute(
                select(func.count())
                .select_from(Invoice)
                .where(
                    Invoice.organisation_id == org_id,
                    Invoice.number.like(f"INV-{year}-%"),
                )
            )
        ).scalar_one()
        invoice.number = f"INV-{year}-{str(count + 1).zfill(4)}"
        invoice.status = InvoiceStatus.sent

        for matter_id in _distinct_matter_ids(invoice):
            await self.activity.log(
                matter_id=matter_id,
                org_id=org_id,
                actor_id=actor_id,
                event_type="invoice_issued",
                payload={"invoice_id": str(invoice.id), "number": invoice.number},
            )

        await self.db.commit()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        return invoice

    # ── Void ──────────────────────────────────────────────────────────────

    async def void_invoice(
        self, invoice_id: uuid.UUID, org_id: uuid.UUID, actor_id: uuid.UUID, reason: str | None
    ) -> Invoice:
        invoice = await self._get_invoice(invoice_id, org_id)
        if invoice.status not in (
            InvoiceStatus.draft,
            InvoiceStatus.sent,
            InvoiceStatus.part_paid,
            InvoiceStatus.overdue,
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invoice cannot be voided from its current status",
            )
        if invoice.amount_paid_kobo > 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cannot void an invoice with recorded payments — a credit note flow is needed instead",
            )

        invoice.status = InvoiceStatus.void
        if reason:
            note = f"Voided: {reason}"
            invoice.notes = f"{invoice.notes}\n\n{note}" if invoice.notes else note

        for matter_id in _distinct_matter_ids(invoice):
            await self.activity.log(
                matter_id=matter_id,
                org_id=org_id,
                actor_id=actor_id,
                event_type="invoice_voided",
                payload={"invoice_id": str(invoice.id), "number": invoice.number, "reason": reason},
            )

        await self.db.commit()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        return invoice

    # ── Delete (empty drafts only) ──────────────────────────────────────────

    async def delete_invoice(self, invoice_id: uuid.UUID, org_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        """Hard-deletes a draft invoice that never had any line items — a
        stray record from an abandoned or duplicated create, not a real
        invoice. Anything with content should be voided instead, which
        preserves the record."""
        invoice = await self._get_invoice(invoice_id, org_id)
        if invoice.status != InvoiceStatus.draft or invoice.line_items:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Only an empty draft invoice (no line items) can be deleted — void it instead",
            )

        client_result = await self.db.execute(select(Client.name).where(Client.id == invoice.client_id))
        client_name = client_result.scalar_one_or_none() or invoice.client_id

        await self.audit.log(
            org_id=org_id,
            actor_id=actor_id,
            action="invoice.deleted",
            entity_type="invoice",
            entity_id=invoice.id,
            summary=f"Deleted empty draft invoice for client '{client_name}'",
        )
        await self.db.delete(invoice)
        await self.db.commit()

    # ── Send to client by email ───────────────────────────────────────────

    async def send_to_client(
        self,
        invoice_id: uuid.UUID,
        org_id: uuid.UUID,
        actor_id: uuid.UUID,
        to: str | None,
        message: str,
    ) -> str:
        """Emails an issued invoice, with its PDF, to the client (or the
        address given). Replies go to the lawyer who sent it."""
        from app.services import email_service

        invoice = await self._get_invoice(invoice_id, org_id)
        if invoice.status == InvoiceStatus.draft:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Issue the invoice before sending it to the client",
            )
        if invoice.status == InvoiceStatus.void:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A void invoice can't be sent"
            )

        client_result = await self.db.execute(select(Client).where(Client.id == invoice.client_id))
        client = client_result.scalar_one()
        recipient = (to or client.email or "").strip()
        if not recipient:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="This client has no email address. Add one on the client's page or type it in.",
            )

        org_result = await self.db.execute(select(Organisation).where(Organisation.id == org_id))
        organisation = org_result.scalar_one()
        actor_result = await self.db.execute(select(User).where(User.id == actor_id))
        actor = actor_result.scalar_one_or_none()

        pdf_bytes = await self.render_pdf(invoice_id, org_id)
        number = invoice.number or "invoice"
        due_text = f"{invoice.due_date.day} {invoice.due_date:%b %Y}" if invoice.due_date else "On receipt"
        try:
            await email_service.send_invoice_email(
                to=recipient,
                client_name=client.name,
                firm_name=organisation.name,
                invoice_number=number,
                amount_text=_format_naira(invoice.net_payable_kobo, invoice.currency),
                due_text=due_text,
                message=message or "",
                pdf_bytes=pdf_bytes,
                reply_to=actor.email if actor else None,
            )
        except email_service.EmailNotConfiguredError:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email sending isn't set up for Lawmate yet, so the invoice was not sent.",
            )
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="The email could not be sent. Try again in a few minutes.",
            )

        await self.audit.log(
            org_id=org_id,
            actor_id=actor_id,
            action="invoice.sent",
            entity_type="invoice",
            entity_id=invoice.id,
            summary=f"Emailed invoice {number} to {recipient}",
        )
        await self.db.commit()
        return recipient

    # ── Mark served (Bill of Charges) ─────────────────────────────────────

    async def mark_served(self, invoice_id: uuid.UUID, org_id: uuid.UUID, served_at: datetime | None) -> Invoice:
        invoice = await self._get_invoice(invoice_id, org_id)
        if not invoice.is_bill_of_charges:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invoice is not marked as a Bill of Charges",
            )
        if invoice.status == InvoiceStatus.draft:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot mark a draft invoice as served"
            )
        invoice.served_at = served_at or datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(invoice, attribute_names=["line_items"])
        return invoice

    # ── Overdue sweep (Celery beat, cross-org) ──────────────────────────────

    async def mark_overdue_invoices(self) -> int:
        """Flips sent/part_paid invoices whose due_date has passed to
        overdue. Cross-org — callers must supply an RLS-bypassed session."""
        result = await self.db.execute(
            select(Invoice).where(
                Invoice.status.in_([InvoiceStatus.sent, InvoiceStatus.part_paid]),
                Invoice.due_date.isnot(None),
                Invoice.due_date < date.today(),
            )
        )
        invoices = result.scalars().all()
        for invoice in invoices:
            invoice.status = InvoiceStatus.overdue
        if invoices:
            await self.db.commit()
        return len(invoices)

    # ── PDF ───────────────────────────────────────────────────────────────

    async def render_pdf(self, invoice_id: uuid.UUID, org_id: uuid.UUID) -> bytes:
        invoice = await self._get_invoice(invoice_id, org_id)

        org_result = await self.db.execute(select(Organisation).where(Organisation.id == org_id))
        organisation = org_result.scalar_one()
        client_result = await self.db.execute(select(Client).where(Client.id == invoice.client_id))
        client = client_result.scalar_one()

        matter_ids = _distinct_matter_ids(invoice)
        matters_by_id: dict[uuid.UUID, Matter] = {}
        if matter_ids:
            matters_result = await self.db.execute(select(Matter).where(Matter.id.in_(matter_ids)))
            for matter in matters_result.scalars().all():
                matters_by_id[matter.id] = matter

        logo = await _load_image(organisation.logo_url, _LOGO_MAX_W, _LOGO_MAX_H)
        letterhead = await _load_image(organisation.letterhead_url, _LETTERHEAD_W, _LETTERHEAD_MAX_H)
        html = build_invoice_html(
            self.jinja_env,
            invoice,
            organisation,
            client,
            [matters_by_id[m] for m in matter_ids if m in matters_by_id],
            logo,
            letterhead,
        )

        buffer = BytesIO()
        # path= lets the template's @font-face rules load app/templates/fonts/.
        result = pisa.CreatePDF(html, dest=buffer, path=os.path.join(self.template_dir, "invoice.html"))
        if result.err:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to render invoice PDF"
            )
        return buffer.getvalue()
