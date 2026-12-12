# backend/app/models/__init__.py
from app.models.activity_log import ActivityLog
from app.models.audit_log import AuditLog
from app.models.billing_transaction import BillingTransaction
from app.models.calendar_event import CalendarEvent, CalendarEventType, CalendarSyncStatus
from app.models.client import Client
from app.models.disbursement import Disbursement, DisbursementType
from app.models.fee_arrangement import FeeArrangement, FeeArrangementType
from app.models.invoice import Invoice, InvoiceStatus
from app.models.invoice_line_item import InvoiceLineItem, LineItemKind
from app.models.lead import Lead, LeadFollowUp, LeadSource, LeadStage
from app.models.matter import Matter, MatterStatus, MatterType
from app.models.matter_document import (
    DocumentStatus,
    DocumentType,
    MatterDocument,
    MatterDocumentVersion,
    MatterEmail,
)

# Note: matter_note module kept for Alembic compatibility but the canonical
# model is now app.models.note.Note (same table: matter_notes)
from app.models.note import Note, NoteType

# Legacy aliases so any existing code using MatterNote / MatterNoteType keeps working
from app.models.note import Note as MatterNote
from app.models.note import NoteType as MatterNoteType
from app.models.notification import Notification
from app.models.organisation import Organisation
from app.models.payment import Payment, PaymentMethod
from app.models.report import Report
from app.models.scheduled_job_run import ScheduledJobRun
from app.models.task import Task, TaskPriority, TaskStatus
from app.models.task_comment import TaskComment
from app.models.task_document_link import TaskDocumentLink
from app.models.task_watcher import TaskWatcher
from app.models.user import OrganisationMember, User

__all__ = [
    "ScheduledJobRun",
    "Organisation",
    "User",
    "OrganisationMember",
    "Client",
    "Lead",
    "LeadFollowUp",
    "LeadSource",
    "LeadStage",
    "Matter",
    "MatterStatus",
    "MatterType",
    "CalendarEvent",
    "CalendarEventType",
    "CalendarSyncStatus",
    "Note",
    "NoteType",
    # Legacy aliases
    "MatterNote",
    "MatterNoteType",
    "Task",
    "TaskStatus",
    "TaskPriority",
    "MatterDocument",
    "MatterDocumentVersion",
    "MatterEmail",
    "DocumentType",
    "DocumentStatus",
    "ActivityLog",
    "AuditLog",
    "BillingTransaction",
    "Report",
    "TaskComment",
    "TaskDocumentLink",
    "TaskWatcher",
    "Notification",
    "FeeArrangement",
    "FeeArrangementType",
    "Invoice",
    "InvoiceStatus",
    "InvoiceLineItem",
    "LineItemKind",
    "Disbursement",
    "DisbursementType",
    "Payment",
    "PaymentMethod",
]
