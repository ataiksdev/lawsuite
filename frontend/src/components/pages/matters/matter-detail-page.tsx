'use client';

import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowLeft,
  Calendar,
  CheckSquare,
  ChevronDown,
  ExternalLink,
  FilePlus2,
  FileText,
  FolderOpen,
  Building2,
  Gavel,
  Loader2,
  MoreHorizontal,
  Pencil,
  Plus,
  RefreshCw,
  Trash2,
  Upload,
  User,
  Wand2,
  HardDrive,
} from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { navigate, useRouteParams } from '@/lib/router';
import { ApiClientError } from '@/lib/api-client';
import { handleApiError, extractErrorMessage } from '@/lib/error-utils';
import {
  syncDriveFolder,
  createDriveFolder,
  changeMatterStatus,
  getMatter,
  type BackendMatter,
  type BackendMatterStatus,
  type BackendMatterType,
} from '@/lib/api/matters';
import { listMembers, type MemberSummary } from '@/lib/api/members';
import { getGoogleIntegrationStatus } from '@/lib/api/integrations';
import { useAuthStore } from '@/lib/auth-store';
import { UserRole } from '@/lib/types';
import { listCalendarEvents, type BackendCalendarEvent } from '@/lib/api/calendar';
import { formatFirmDate, formatFirmDateTime, formatFirmShortDateTime } from '@/lib/datetime';
import { Skeleton } from '@/components/ui/skeleton';
import { ListSkeleton } from '@/components/shared/list-skeleton';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import {
  listMatterTasks,
  updateTask,
  createTask,
  deleteTask,
  type BackendTask,
  type BackendTaskStatus,
  type BackendTaskPriority,
} from '@/lib/api/tasks';
import {
  addDocumentVersion,
  deleteDocument,
  generateDocumentFromTemplate,
  getDocumentVersions,
  getTemplateVariables,
  listDocuments,
  listDriveFiles,
  listTemplates,
  updateDocumentStatus,
  type BackendDocument,
  type BackendDocumentStatus,
  type BackendDocumentType,
  type BackendDocumentVersion,
  type DriveFileResponse,
  type TemplateFileResponse,
  type TemplateVariable,
} from '@/lib/api/documents';

import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { DocumentFormDialog } from './components/document-form-dialog';
import { UploadDocumentDialog } from './components/upload-document-dialog';
import { LinkDriveFolderDialog } from './components/link-drive-folder-dialog';
import { MatterEventsSection } from './components/matter-events-section';
import { MatterNotesSection } from './components/matter-notes-section';
import { MatterBillingSection } from './components/matter-billing-section';

// ── Task section helpers ──────────────────────────────────────────────────────

const TASK_PRIORITY_STYLE: Record<BackendTaskPriority, string> = {
  low:    'border-slate-200 bg-slate-50 text-slate-600',
  medium: 'border-amber-200 bg-amber-50 text-amber-700',
  high:   'border-red-200 bg-red-50 text-red-700',
};

const TASK_STATUS_STYLE: Record<BackendTaskStatus, string> = {
  todo:        'border-slate-200 bg-slate-50 text-slate-600',
  in_progress: 'border-blue-200 bg-blue-50 text-blue-700',
  done:        'border-emerald-200 bg-emerald-50 text-emerald-700',
  cancelled:   'border-slate-200 bg-slate-100 text-slate-400',
  archived:    'border-slate-200 bg-slate-100 text-slate-400',
};

function taskStatusLabel(s: BackendTaskStatus) {
  return s.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function MatterTasksSection({ matterId, members }: { matterId: string; members: MemberSummary[] }) {
  const [tasks, setTasks] = React.useState<BackendTask[]>([]);
  const [isLoading, setIsLoading] = React.useState(true);
  const [busyId, setBusyId] = React.useState<string | null>(null);
  const [showForm, setShowForm] = React.useState(false);
  const [newTitle, setNewTitle] = React.useState('');
  const [newPriority, setNewPriority] = React.useState<BackendTaskPriority>('medium');
  const [newAssignee, setNewAssignee] = React.useState('unassigned');
  const [savingNew, setSavingNew] = React.useState(false);
  const memberNameById = React.useMemo(() => new Map(members.map((m) => [m.id, m.full_name])), [members]);
  // Guards against a second submission landing before React re-renders the
  // disabled button (fast double-click, or a retry after a network error
  // made the first request look like it failed). Regenerated after each
  // successful create so the next task doesn't reuse a spent key — a retry
  // of a failed attempt still reuses the same one, which is the point.
  const submittingRef = React.useRef(false);
  const idempotencyKeyRef = React.useRef<string>(crypto.randomUUID());

  React.useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    listMatterTasks(matterId, { page_size: 100 })
      .then((r) => { if (!cancelled) setTasks(r.items); })
      .catch(() => {})
      .finally(() => { if (!cancelled) setIsLoading(false); });
    return () => { cancelled = true; };
  }, [matterId]);

  const handleStatusChange = async (task: BackendTask, status: BackendTaskStatus) => {
    setBusyId(task.id);
    try {
      const updated = await updateTask(matterId, task.id, { status });
      setTasks((cur) => cur.map((t) => t.id === updated.id ? updated : t));
    } catch (e) {
      handleApiError(e, 'Unable to update task.');
    } finally {
      setBusyId(null);
    }
  };

  const handleCreate = async () => {
    if (!newTitle.trim() || submittingRef.current) return;
    submittingRef.current = true;
    setSavingNew(true);
    try {
      const created = await createTask(matterId, {
        title: newTitle.trim(), priority: newPriority,
        assigned_to: newAssignee === 'unassigned' ? undefined : newAssignee,
        idempotency_key: idempotencyKeyRef.current,
      });
      setTasks((cur) => [created, ...cur]);
      setNewTitle(''); setNewPriority('medium'); setNewAssignee('unassigned');
      setShowForm(false);
      idempotencyKeyRef.current = crypto.randomUUID();
      toast.success('Task created.');
    } catch (e) {
      handleApiError(e, 'Unable to create task.');
    } finally {
      submittingRef.current = false;
      setSavingNew(false);
    }
  };

  const handleDelete = async (task: BackendTask) => {
    setBusyId(task.id);
    try {
      await deleteTask(matterId, task.id);
      setTasks((cur) => cur.filter((t) => t.id !== task.id));
      toast.success('Task deleted.');
    } catch (e) {
      handleApiError(e, 'Unable to delete task.');
    } finally {
      setBusyId(null);
    }
  };

  const todo = tasks.filter((t) => t.status === 'todo').length;
  const inProg = tasks.filter((t) => t.status === 'in_progress').length;
  const done = tasks.filter((t) => t.status === 'done').length;

  return (
    <Card className="shadow-sm lg:col-span-2">
      <CardContent className="space-y-4 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <CheckSquare className="h-4 w-4 text-slate-500" aria-hidden="true" />
            <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">Tasks</h3>
            {!isLoading && tasks.length > 0 && (
              <div className="flex flex-wrap items-center gap-1">
                <Badge className="text-xs border border-slate-200 bg-slate-100 text-slate-600">{todo} todo</Badge>
                <Badge className="text-xs border border-blue-200 bg-blue-50 text-blue-700">{inProg} in progress</Badge>
                <Badge className="text-xs border border-emerald-200 bg-emerald-50 text-emerald-700">{done} done</Badge>
              </div>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => navigate('/tasks')} className="text-xs h-8">
              Full Board
            </Button>
            <Button size="sm" className="h-8 text-xs bg-emerald-600 hover:bg-emerald-700 text-white" onClick={() => setShowForm((v) => !v)}>
              <Plus className="h-3.5 w-3.5 mr-1" /> Add Task
            </Button>
          </div>
        </div>

        {showForm && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/40 dark:bg-emerald-950/10 p-4 space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Input aria-label="Task title" className="sm:col-span-1 h-8 text-xs" placeholder="Task title…" value={newTitle} onChange={(e) => setNewTitle(e.target.value)} />
              <Select value={newPriority} onValueChange={(v) => setNewPriority(v as BackendTaskPriority)}>
                <SelectTrigger aria-label="Priority" className="h-8 text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="low">Low</SelectItem>
                  <SelectItem value="medium">Medium</SelectItem>
                  <SelectItem value="high">High</SelectItem>
                </SelectContent>
              </Select>
              <Select value={newAssignee} onValueChange={setNewAssignee}>
                <SelectTrigger aria-label="Assign to" className="h-8 text-xs"><SelectValue placeholder="Assign to…" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="unassigned">Unassigned</SelectItem>
                  {members.map((m) => <SelectItem key={m.id} value={m.id}>{m.full_name}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div className="flex gap-2">
              <Button size="sm" className="h-7 text-xs bg-emerald-600 hover:bg-emerald-700 text-white" disabled={savingNew || !newTitle.trim()} onClick={() => void handleCreate()}>
                {savingNew ? <Loader2 className="h-3 w-3 animate-spin mr-1" /> : null} Save Task
              </Button>
              <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setShowForm(false)}>Cancel</Button>
            </div>
          </div>
        )}

        {isLoading ? (
          <ListSkeleton rows={2} label="Loading tasks" />
        ) : tasks.length === 0 ? (
          <p className="text-sm text-slate-500">No tasks for this matter yet. Use Add Task to create one.</p>
        ) : (
          <div className="space-y-2">
            {tasks.map((task) => (
              <div key={task.id} className={cn('flex flex-col gap-2 sm:flex-row sm:items-center rounded-lg border p-3 transition-colors', task.status === 'done' ? 'opacity-60' : '')}>
                <div className="min-w-0 flex-1">
                  <p className={cn('text-sm font-medium text-slate-800 dark:text-slate-200', (task.status === 'cancelled' || task.status === 'archived') && 'line-through text-slate-400')}>{task.title}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-2">
                    <Badge className={cn('text-xs border', TASK_PRIORITY_STYLE[task.priority])}>{task.priority}</Badge>
                    {task.assigned_to && (
                      <span className="text-xs text-slate-400">{memberNameById.get(task.assigned_to) ?? 'Assigned'}</span>
                    )}
                    {task.due_date && (
                      <span className={cn('text-xs', new Date(task.due_date) < new Date() && task.status !== 'done' && task.status !== 'cancelled' && task.status !== 'archived' ? 'text-red-500' : 'text-slate-400')}>
                        Due {formatDate(task.due_date)}
                      </span>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <Select
                    value={task.status}
                    disabled={busyId === task.id}
                    onValueChange={(v) => void handleStatusChange(task, v as BackendTaskStatus)}
                  >
                    <SelectTrigger aria-label={`Status of ${task.title}`} className="h-7 w-[130px] text-xs">
                      {busyId === task.id ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="todo">To Do</SelectItem>
                      <SelectItem value="in_progress">In Progress</SelectItem>
                      <SelectItem value="done">Done</SelectItem>
                      <SelectItem value="cancelled">Cancelled</SelectItem>
                      <SelectItem value="archived">Archived</SelectItem>
                    </SelectContent>
                  </Select>
                  <Button
                    variant="ghost" size="icon"
                    aria-label={`Delete task ${task.title}`}
                    className="h-7 w-7 text-slate-300 hover:text-red-500"
                    disabled={busyId === task.id}
                    onClick={() => void handleDelete(task)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function formatDate(dateStr: string): string {
  return formatFirmDate(dateStr);
}

function formatDateTime(dateStr: string): string {
  return formatFirmDateTime(dateStr);
}

// Event types that make the "next court date" in the matter header.
const HEADER_EVENT_TYPES = new Set(['court_date', 'deadline']);

function nextHearing(events: BackendCalendarEvent[]): BackendCalendarEvent | null {
  const now = Date.now();
  return (
    events
      .filter((event) => HEADER_EVENT_TYPES.has(event.event_type) && new Date(event.starts_at).getTime() >= now)
      .sort((a, b) => +new Date(a.starts_at) - +new Date(b.starts_at))[0] ?? null
  );
}

function MatterPageSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading matter">
      <div className="flex items-start gap-4">
        <Skeleton className="h-9 w-9 shrink-0" />
        <div className="min-w-0 flex-1 space-y-3">
          <div className="flex gap-2">
            <Skeleton className="h-5 w-28" />
            <Skeleton className="h-5 w-16" />
            <Skeleton className="h-5 w-20" />
          </div>
          <Skeleton className="h-8 w-3/4 max-w-md" />
          <div className="flex flex-wrap gap-3">
            <Skeleton className="h-4 w-32" />
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-4 w-36" />
          </div>
        </div>
      </div>
      <Skeleton className="h-9 w-full" />
      <Card className="shadow-sm">
        <CardContent className="space-y-3 p-6">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-14 w-full" />
          <Skeleton className="h-14 w-full" />
        </CardContent>
      </Card>
    </div>
  );
}

function statusBadgeClass(status: BackendMatterStatus): string {
  const map: Record<BackendMatterStatus, string> = {
    intake: 'badge-intake',
    open: 'badge-open',
    pending: 'badge-pending',
    in_review: 'badge-in_review',
    closed: 'badge-closed',
    archived: 'badge-archived',
  };
  return map[status];
}

function statusLabel(status: BackendMatterStatus): string {
  return status.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function matterTypeBadgeClass(type: BackendMatterType): string {
  const map: Record<BackendMatterType, string> = {
    advisory:
      'bg-teal-50 text-teal-700 border-teal-200 dark:bg-teal-950/30 dark:text-teal-300 dark:border-teal-800',
    // Neutral on purpose: red is kept for overdue items and errors.
    litigation:
      'bg-stone-100 text-stone-800 border-stone-300 dark:bg-stone-800/60 dark:text-stone-200 dark:border-stone-600',
    compliance:
      'bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-950/30 dark:text-purple-300 dark:border-purple-800',
    drafting:
      'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/30 dark:text-blue-300 dark:border-blue-800',
    transactional:
      'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/30 dark:text-amber-300 dark:border-amber-800',
    corporate:
      'bg-cyan-50 text-cyan-700 border-cyan-200 dark:bg-cyan-950/30 dark:text-cyan-300 dark:border-cyan-800',
    property:
      'bg-lime-50 text-lime-700 border-lime-200 dark:bg-lime-950/30 dark:text-lime-300 dark:border-lime-800',
    intellectual_property:
      'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950/30 dark:text-indigo-300 dark:border-indigo-800',
    labour:
      'bg-orange-50 text-orange-800 border-orange-200 dark:bg-orange-950/30 dark:text-orange-300 dark:border-orange-800',
    adr:
      'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-950/30 dark:text-sky-300 dark:border-sky-800',
    probate:
      'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950/30 dark:text-violet-300 dark:border-violet-800',
    entertainment:
      'bg-pink-50 text-pink-700 border-pink-200 dark:bg-pink-950/30 dark:text-pink-300 dark:border-pink-800',
    sports:
      'bg-green-50 text-green-700 border-green-200 dark:bg-green-950/30 dark:text-green-300 dark:border-green-800',
    audit:
      'bg-slate-50 text-slate-700 border-slate-200 dark:bg-slate-900/50 dark:text-slate-300 dark:border-slate-700',
  };
  return map[type];
}

function matterTypeLabel(type: BackendMatterType): string {
  if (type === 'adr') return 'ADR';
  return type.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function documentTypeLabel(type: BackendDocumentType): string {
  return type.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function documentStatusBadgeClass(status: BackendDocumentStatus): string {
  const map: Record<BackendDocumentStatus, string> = {
    draft: 'badge-todo',
    pending_signature: 'badge-pending',
    signed: 'badge-done',
    superseded: 'badge-archived',
  };
  return map[status];
}

function documentStatusLabel(status: BackendDocumentStatus): string {
  return status.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

const MATTER_TABS = [
  { value: 'tasks', label: 'Tasks', short: 'Tasks' },
  { value: 'documents', label: 'Documents', short: 'Docs' },
  { value: 'notes', label: 'Notes', short: 'Notes' },
  { value: 'events', label: 'Court dates', short: 'Dates' },
  { value: 'billing', label: 'Billing', short: 'Billing' },
] as const;

type MatterTab = (typeof MATTER_TABS)[number]['value'];

function isMatterTab(value: string | null): value is MatterTab {
  return MATTER_TABS.some((tab) => tab.value === value);
}

const STATUS_OPTIONS: BackendMatterStatus[] = [
  'intake',
  'open',
  'pending',
  'in_review',
  'closed',
  'archived',
];

const DOCUMENT_STATUS_OPTIONS: BackendDocumentStatus[] = [
  'draft',
  'pending_signature',
  'signed',
  'superseded',
];

const DOCUMENT_TYPE_OPTIONS: BackendDocumentType[] = [
  'engagement_letter',
  'memo',
  'contract',
  'filing',
  'correspondence',
  'report',
  'other',
];

function AddVersionDialog({
  open,
  onOpenChange,
  matterId,
  document,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  matterId: string;
  document: BackendDocument | null;
  onSaved: (document: BackendDocument) => void;
}) {
  const [driveFileId, setDriveFileId] = useState('');
  const [driveUrl, setDriveUrl] = useState('');
  const [label, setLabel] = useState('');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) {
      setDriveFileId('');
      setDriveUrl('');
      setLabel('');
      setNotes('');
    }
  }, [open]);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!document) {
      return;
    }

    setSaving(true);
    try {
      const updated = await addDocumentVersion(matterId, document.id, {
        drive_file_id: driveFileId.trim(),
        drive_url: driveUrl.trim(),
        label: label.trim() || undefined,
        notes: notes.trim() || undefined,
      });
      onSaved(updated);
      toast.success(`Added version ${updated.current_version} to "${updated.name}".`);
      onOpenChange(false);
    } catch (error) {
      handleApiError(error, 'Unable to add document version.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[560px]">
        <DialogHeader>
          <DialogTitle>Add Document Version</DialogTitle>
          <DialogDescription>
            Upload the next Drive-backed version for {document?.name || 'this document'}.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="version-drive-file-id">Google Drive File ID</Label>
            <Input
              id="version-drive-file-id"
              value={driveFileId}
              onChange={(event) => setDriveFileId(event.target.value)}
              placeholder="1aBcDeFgHiJkLmNoPqRsTuVwXyZ"
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="version-drive-url">Drive URL</Label>
            <Input
              id="version-drive-url"
              value={driveUrl}
              onChange={(event) => setDriveUrl(event.target.value)}
              placeholder="https://drive.google.com/file/d/..."
            />
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="version-label">Label</Label>
              <Input
                id="version-label"
                value={label}
                onChange={(event) => setLabel(event.target.value)}
                placeholder="signed copy"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="version-notes">Notes</Label>
              <Input
                id="version-notes"
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                placeholder="Optional change notes"
              />
            </div>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={saving || !driveFileId.trim() || !driveUrl.trim()}
              className="bg-emerald-600 text-white hover:bg-emerald-700"
            >
              {saving ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Saving...
                </>
              ) : (
                'Add Version'
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function GenerateTemplateDialog({
  open,
  onOpenChange,
  matterId,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  matterId: string;
  onSaved: (document: BackendDocument) => void;
}) {
  const [templates, setTemplates] = useState<TemplateFileResponse[]>([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState('');
  const [documentName, setDocumentName] = useState('');
  const [documentType, setDocumentType] = useState<BackendDocumentType>('other');
  const [variables, setVariables] = useState<TemplateVariable[]>([]);
  const [variableValues, setVariableValues] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [variablesLoading, setVariablesLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setTemplates([]);
      setSelectedTemplateId('');
      setDocumentName('');
      setDocumentType('other');
      setVariables([]);
      setVariableValues({});
      setError(null);
      return;
    }

    let cancelled = false;

    async function loadTemplates() {
      setLoading(true);
      setError(null);
      try {
        const response = await listTemplates(matterId);
        if (!cancelled) {
          setTemplates(response);
        }
      } catch (err) {
        if (!cancelled) {
          const message =
            err instanceof ApiClientError ? err.detail : 'Unable to load templates.';
          setError(message);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void loadTemplates();
    return () => {
      cancelled = true;
    };
  }, [matterId, open]);

  // Whenever the selected template changes, detect its {{variables}} and
  // pre-fill the ones we already know (client name, matter ref, etc.).
  useEffect(() => {
    if (!selectedTemplateId) {
      setVariables([]);
      setVariableValues({});
      return;
    }

    let cancelled = false;

    async function loadVariables() {
      setVariablesLoading(true);
      try {
        const detected = await getTemplateVariables(matterId, selectedTemplateId);
        if (!cancelled) {
          setVariables(detected);
          setVariableValues(Object.fromEntries(detected.map((v) => [v.key, v.default])));
        }
      } catch (err) {
        if (!cancelled) {
          handleApiError(err, 'Unable to read this template’s placeholders.');
          setVariables([]);
          setVariableValues({});
        }
      } finally {
        if (!cancelled) {
          setVariablesLoading(false);
        }
      }
    }

    void loadVariables();
    return () => {
      cancelled = true;
    };
  }, [matterId, selectedTemplateId]);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);

    try {
      const extraSubstitutions = Object.fromEntries(
        Object.entries(variableValues).map(([key, value]) => [`{{${key}}}`, value])
      );

      const response = await generateDocumentFromTemplate(matterId, {
        template_file_id: selectedTemplateId,
        document_name: documentName.trim(),
        doc_type: documentType,
        extra_substitutions: extraSubstitutions,
      });
      onSaved(response);
      toast.success(`Generated "${response.name}" from template.`);
      onOpenChange(false);
    } catch (error) {
      handleApiError(error, 'Unable to generate document from template.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[600px]">
        <DialogHeader>
          <DialogTitle>Generate from Template</DialogTitle>
          <DialogDescription>
            Use a Google Docs template and link the generated file to this matter.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4">
          {loading ? (
            <div className="flex items-center gap-3 rounded-lg bg-slate-50 p-4 text-sm text-slate-500 dark:bg-slate-900 dark:text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin text-emerald-600" />
              Loading templates...
            </div>
          ) : error ? (
            error.toLowerCase().includes('google workspace is not connected') ? (
              <div className="rounded-lg border border-dashed border-slate-300 p-4 text-center dark:border-slate-700">
                <p className="mb-3 text-sm text-slate-600 dark:text-slate-400">
                  This matter needs Google Workspace connected to generate documents from templates.
                </p>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => { onOpenChange(false); navigate('/admin/integrations'); }}
                >
                  <ExternalLink className="mr-1.5 h-3.5 w-3.5" />
                  Connect Google Workspace
                </Button>
              </div>
            ) : (
              <div className="rounded-lg bg-red-50 p-4 text-sm text-red-700 dark:bg-red-950/20 dark:text-red-300">
                {error}
              </div>
            )
          ) : (
            <>
              <div className="space-y-2">
                <Label htmlFor="matter-detail-template">Template</Label>
                <Select value={selectedTemplateId} onValueChange={setSelectedTemplateId}>
                  <SelectTrigger id="matter-detail-template">
                    <SelectValue placeholder="Choose a template" />
                  </SelectTrigger>
                  <SelectContent>
                    {templates.map((template) => (
                      <SelectItem key={template.file_id} value={template.file_id}>
                        {template.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="generated-document-name">Document Name</Label>
                  <Input
                    id="generated-document-name"
                    value={documentName}
                    onChange={(event) => setDocumentName(event.target.value)}
                    placeholder="Matter Status Memo"
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="matter-detail-document-type">Document Type</Label>
                  <Select
                    value={documentType}
                    onValueChange={(value) => setDocumentType(value as BackendDocumentType)}
                  >
                    <SelectTrigger id="matter-detail-document-type">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {DOCUMENT_TYPE_OPTIONS.map((type) => (
                        <SelectItem key={type} value={type}>
                          {documentTypeLabel(type)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>
              {selectedTemplateId && (
                <div className="space-y-2">
                  <Label>Template Fields</Label>
                  {variablesLoading ? (
                    <div className="flex items-center gap-2 text-xs text-slate-500">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Reading placeholders from this template...
                    </div>
                  ) : variables.length === 0 ? (
                    <p className="text-xs text-slate-500">
                      This template has no {'{{placeholders}}'} to fill in.
                    </p>
                  ) : (
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {variables.map((variable) => (
                        <div key={variable.key} className="space-y-1.5">
                          <Label htmlFor={`template-var-${variable.key}`} className="text-xs text-slate-500">
                            {variable.label}
                          </Label>
                          <Input
                            id={`template-var-${variable.key}`}
                            value={variableValues[variable.key] ?? ''}
                            onChange={(event) =>
                              setVariableValues((current) => ({
                                ...current,
                                [variable.key]: event.target.value,
                              }))
                            }
                            placeholder={`{{${variable.key}}}`}
                          />
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={saving || loading || !selectedTemplateId || !documentName.trim()}
              className="bg-emerald-600 text-white hover:bg-emerald-700"
            >
              {saving ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Generating...
                </>
              ) : (
                <>
                  <Wand2 className="mr-2 h-4 w-4" />
                  Generate
                </>
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function DriveFilesDialog({
  open,
  onOpenChange,
  matterId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  matterId: string;
}) {
  const [files, setFiles] = useState<DriveFileResponse[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }

    let cancelled = false;

    async function loadFiles() {
      setIsLoading(true);
      setError(null);
      try {
        const response = await listDriveFiles(matterId);
        if (!cancelled) {
          setFiles(response);
        }
      } catch (err) {
        if (!cancelled) {
          const message =
            err instanceof ApiClientError ? err.detail : 'Unable to load Drive files.';
          setError(message);
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    }

    void loadFiles();

    return () => {
      cancelled = true;
    };
  }, [matterId, open]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[720px]">
        <DialogHeader>
          <DialogTitle>Drive Files</DialogTitle>
          <DialogDescription>
            Files currently visible inside this matter&apos;s Drive folder.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          {isLoading ? (
            <div className="flex items-center gap-3 rounded-lg bg-slate-50 p-4 text-sm text-slate-500 dark:bg-slate-900 dark:text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin text-emerald-600" />
              Loading Drive files...
            </div>
          ) : error ? (
            <div className="rounded-lg bg-red-50 p-4 text-sm text-red-700 dark:bg-red-950/20 dark:text-red-300">
              {error}
            </div>
          ) : files.length === 0 ? (
            <div className="rounded-lg bg-slate-50 p-4 text-sm text-slate-500 dark:bg-slate-900 dark:text-slate-400">
              No Drive files were returned for this matter.
            </div>
          ) : (
            files.map((file) => (
              <div
                key={file.id}
                className="flex items-center justify-between gap-4 rounded-lg border border-slate-100 p-3 dark:border-slate-800"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                    {file.name}
                  </p>
                  <p className="truncate text-xs text-slate-500">
                    {file.mime_type}
                    {file.modified_time ? ` · Updated ${formatDateTime(file.modified_time)}` : ''}
                  </p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => window.open(file.web_view_link, '_blank', 'noopener,noreferrer')}
                >
                  <ExternalLink className="mr-1.5 h-3.5 w-3.5" />
                  Open
                </Button>
              </div>
            ))
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function MatterDetailPage() {
  const params = useRouteParams();
  const matterId = params.id;

  const [matter, setMatter] = useState<BackendMatter | null>(null);
  const [members, setMembers] = useState<MemberSummary[]>([]);
  const [documents, setDocuments] = useState<BackendDocument[]>([]);
  const [expandedDocumentId, setExpandedDocumentId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [documentsLoading, setDocumentsLoading] = useState(true);
  const [events, setEvents] = useState<BackendCalendarEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [isUpdatingStatus, setIsUpdatingStatus] = useState(false);
  const [documentsError, setDocumentsError] = useState<string | null>(null);
  const [isUploadDialogOpen, setIsUploadDialogOpen] = useState(false);
  const [isLinkFolderDialogOpen, setIsLinkFolderDialogOpen] = useState(false);
  const [isSyncingFolder, setIsSyncingFolder] = useState(false);
  const [isLinkDialogOpen, setIsLinkDialogOpen] = useState(false);
  const [isGenerateDialogOpen, setIsGenerateDialogOpen] = useState(false);
  const [isDriveFilesDialogOpen, setIsDriveFilesDialogOpen] = useState(false);
  const [pendingDeleteDocument, setPendingDeleteDocument] = useState<BackendDocument | null>(null);
  const [selectedDocumentForVersion, setSelectedDocumentForVersion] = useState<BackendDocument | null>(null);
  const [isDeletingDocument, setIsDeletingDocument] = useState(false);
  const [updatingDocumentId, setUpdatingDocumentId] = useState<string | null>(null);
  // null = still checking. Drives whether Browse Drive / From Template are
  // usable — checked proactively so the user sees a disabled state instead
  // of opening a dialog only to have it fail.
  const [googleConnected, setGoogleConnected] = useState<boolean | null>(null);
  const isAdmin = useAuthStore((state) => state.user?.role === UserRole.ADMIN);
  // Remember the open tab per matter, so coming back from an invoice or the
  // edit form lands where the lawyer left off.
  const tabStorageKey = matterId ? `lawmate.matterTab.${matterId}` : null;
  const [activeTab, setActiveTabState] = useState<MatterTab>(() => {
    if (typeof window === 'undefined' || !tabStorageKey) return 'tasks';
    try {
      const saved = sessionStorage.getItem(tabStorageKey);
      return isMatterTab(saved) ? saved : 'tasks';
    } catch {
      return 'tasks';
    }
  });
  const setActiveTab = (value: string) => {
    if (!isMatterTab(value)) return;
    setActiveTabState(value);
    if (tabStorageKey) {
      try {
        sessionStorage.setItem(tabStorageKey, value);
      } catch {
        // ignore
      }
    }
  };

  useEffect(() => {
    let cancelled = false;
    getGoogleIntegrationStatus()
      .then((status) => { if (!cancelled) setGoogleConnected(status.connected); })
      .catch(() => { if (!cancelled) setGoogleConnected(false); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!matterId) {
      setError('No matter id was provided.');
      setIsLoading(false);
      return;
    }

    let cancelled = false;
    setIsLoading(true);
    setDocumentsLoading(true);
    setError(null);
    setDocumentsError(null);

    // Every request starts at once and the page shows as soon as the matter
    // itself arrives; members, documents and dates fill in as they land.
    // Waiting on all of them in turn cost several round trips per visit.
    getMatter(matterId)
      .then((matterResponse) => {
        if (!cancelled) setMatter(matterResponse);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ApiClientError ? err.detail : 'Unable to load this matter.');
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    listMembers()
      .then((memberResponse) => {
        if (!cancelled) setMembers(memberResponse.filter((member) => member.is_active));
      })
      .catch(() => {
        // Names fall back to "Assigned"; nothing else depends on this.
      });

    listDocuments(matterId)
      .then((documentResponse) => {
        if (!cancelled) setDocuments(documentResponse);
      })
      .catch((documentError) => {
        if (!cancelled) {
          setDocumentsError(
            documentError instanceof ApiClientError
              ? documentError.detail
              : 'Unable to load document records for this matter.'
          );
          setDocuments([]);
        }
      })
      .finally(() => {
        if (!cancelled) setDocumentsLoading(false);
      });

    listCalendarEvents({ matter_id: matterId })
      .then((response) => {
        if (!cancelled) setEvents(response.items);
      })
      .catch(() => {
        // The header simply shows no next date.
      });

    return () => {
      cancelled = true;
    };
  }, [matterId]);

  const upcoming = useMemo(() => nextHearing(events), [events]);

  const assignedTo = matter?.assigned_to;
  const assigneeName = useMemo(() => {
    if (!assignedTo) {
      return 'Unassigned';
    }
    if (members.length === 0) {
      return null; // still loading; avoid flashing "Assigned"
    }
    return members.find((member) => member.id === assignedTo)?.full_name || 'Assigned';
  }, [assignedTo, members]);

  const upsertDocument = (document: BackendDocument) => {
    setDocuments((current) => {
      const existingIndex = current.findIndex((entry) => entry.id === document.id);
      if (existingIndex === -1) {
        return [document, ...current];
      }

      const next = [...current];
      next[existingIndex] = document;
      return next;
    });
  };

  const handleDocumentSaved = (document: BackendDocument) => {
    upsertDocument(document);
    setDocumentsError(null);
    setIsLinkDialogOpen(false);
    setIsGenerateDialogOpen(false);
  };

  const handleDocumentStatusChange = async (
    document: BackendDocument,
    nextStatus: BackendDocumentStatus
  ) => {
    if (!matter || nextStatus === document.status) {
      return;
    }

    setUpdatingDocumentId(document.id);
    try {
      const updated = await updateDocumentStatus(matter.id, document.id, nextStatus);
      upsertDocument(updated);
      toast.success(`Updated "${updated.name}" to ${documentStatusLabel(updated.status)}.`);
    } catch (error) {
      handleApiError(error, 'Unable to update document status.');
    } finally {
      setUpdatingDocumentId(null);
    }
  };

  const handleExpandDocument = async (documentId: string) => {
    if (!matter) {
      return;
    }

    if (expandedDocumentId === documentId) {
      setExpandedDocumentId(null);
      return;
    }

    setExpandedDocumentId(documentId);
    try {
      const versions = await getDocumentVersions(matter.id, documentId);
      setDocuments((current) =>
        current.map((entry) =>
          entry.id === documentId ? { ...entry, versions } : entry
        )
      );
    } catch (error) {
      const message =
        error instanceof ApiClientError ? error.detail : 'Unable to load document versions.';
      toast.error(message);
    }
  };

  const handleDeleteDocument = async () => {
    if (!matter || !pendingDeleteDocument) {
      return;
    }

    setIsDeletingDocument(true);
    try {
      await deleteDocument(matter.id, pendingDeleteDocument.id);
      setDocuments((current) =>
        current.filter((entry) => entry.id !== pendingDeleteDocument.id)
      );
      toast.success(`"${pendingDeleteDocument.name}" removed from this matter.`);
      setPendingDeleteDocument(null);
    } catch (error) {
      handleApiError(error, 'Unable to remove document.');
    } finally {
      setIsDeletingDocument(false);
    }
  };

  const handleStatusChange = async (nextStatus: BackendMatterStatus) => {
    if (!matter || nextStatus === matter.status) {
      return;
    }

    setIsUpdatingStatus(true);
    try {
      const updatedMatter = await changeMatterStatus(matter.id, { status: nextStatus });
      setMatter(updatedMatter);
      toast.success(`Matter moved to ${statusLabel(updatedMatter.status)}.`);
    } catch (err) {
      handleApiError(err, 'Unable to change matter status.');
    } finally {
      setIsUpdatingStatus(false);
    }
  };

  const handleSyncFolder = async () => {
    if (!matter?.drive_folder_id) return;
    setIsSyncingFolder(true);
    try {
      const result = await syncDriveFolder(matter.id);
      if (result.imported_count > 0) {
        // Reload the document list to show newly imported files
        const updated = await listDocuments(matter.id);
        setDocuments(updated);
        toast.success(`Synced — ${result.imported_count} new document${result.imported_count !== 1 ? 's' : ''} imported.`);
      } else {
        toast.success('Folder synced — no new files found.');
      }
    } catch (err) {
      handleApiError(err, 'Unable to sync Drive folder.');
    } finally {
      setIsSyncingFolder(false);
    }
  };

  const [isCreatingFolder, setIsCreatingFolder] = useState(false);

  const handleCreateFolder = async () => {
    if (!matter) return;
    setIsCreatingFolder(true);
    try {
      const result = await createDriveFolder(matter.id);
      // Update matter state with the new folder details
      setMatter({
        ...matter,
        drive_folder_id: result.folder_id,
        drive_folder_url: result.folder_url,
      });
      toast.success('Drive folder created and linked to this matter.');
    } catch (err) {
      handleApiError(err, 'Unable to create Drive folder.');
    } finally {
      setIsCreatingFolder(false);
    }
  };

  if (isLoading) {
    return <MatterPageSkeleton />;
  }

  if (error || !matter) {
    return (
      <Card className="shadow-sm">
        <CardContent className="space-y-4 py-8">
          <p className="text-sm text-slate-600 dark:text-slate-400">
            {error || 'Matter not found.'}
          </p>
          <Button variant="outline" onClick={() => navigate('/matters')}>
            Back to Matters
          </Button>
        </CardContent>
      </Card>
    );
  }

  const courtLine = [matter.court, matter.court_division].filter(Boolean).join(', ');
  const partiesLine = [
    matter.judge ? matter.judge : null,
    matter.opposing_party ? `v. ${matter.opposing_party}` : null,
    matter.opposing_counsel ? `Opposing counsel: ${matter.opposing_counsel}` : null,
  ].filter(Boolean) as string[];

  return (
    <div className="space-y-5 sm:space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 items-start gap-2 sm:gap-4">
          <Button
            variant="ghost"
            size="icon"
            aria-label="Back to matters"
            onClick={() => navigate('/matters')}
            className="mt-0.5 h-9 w-9 shrink-0 text-slate-500 hover:text-slate-700"
          >
            <ArrowLeft className="h-5 w-5" />
          </Button>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 sm:gap-3">
              <span className="font-mono text-sm font-medium text-slate-500 dark:text-slate-400">
                {matter.reference_no}
              </span>
              <Badge variant="outline" className={cn('border text-xs', statusBadgeClass(matter.status))}>
                {statusLabel(matter.status)}
              </Badge>
              <Badge
                variant="outline"
                className={cn('border text-xs', matterTypeBadgeClass(matter.matter_type))}
              >
                {matterTypeLabel(matter.matter_type)}
              </Badge>
            </div>
            <h1 className="page-title mt-1 break-words">{matter.title}</h1>
            {(matter.suit_no || courtLine) && (
              <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm font-medium text-slate-700 dark:text-slate-300">
                <Gavel className="h-3.5 w-3.5 shrink-0 text-slate-500" aria-hidden="true" />
                {matter.suit_no && <span className="font-mono">{matter.suit_no}</span>}
                {matter.suit_no && courtLine && <span className="text-slate-400" aria-hidden="true">·</span>}
                {courtLine && <span>{courtLine}</span>}
              </p>
            )}
            {partiesLine.length > 0 && (
              <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">{partiesLine.join(' · ')}</p>
            )}
            {upcoming && (
              <button
                type="button"
                onClick={() => setActiveTab('events')}
                className="mt-2 inline-flex max-w-full items-center gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-left text-sm text-amber-900 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200 dark:hover:bg-amber-950/50"
              >
                <Calendar className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">
                  {upcoming.event_type === 'court_date' ? 'Next court date' : 'Next deadline'}:{' '}
                  <strong className="font-semibold">{formatFirmShortDateTime(upcoming.starts_at)}</strong>
                  {upcoming.location ? ` · ${upcoming.location}` : ''}
                </span>
              </button>
            )}
            {matter.description && (
              <p
                className="mt-2 line-clamp-2 max-w-3xl text-sm leading-6 text-slate-600 dark:text-slate-400"
                title={matter.description}
              >
                {matter.description}
              </p>
            )}
            <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1">
              {matter.client && (
                <button
                  type="button"
                  onClick={() => navigate(`/clients/${matter.client_id}`)}
                  className="flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-800 hover:underline dark:text-slate-400 dark:hover:text-slate-200"
                >
                  <Building2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{matter.client.name}</span>
                </button>
              )}
              <span className="flex items-center gap-1.5 text-sm text-slate-500 dark:text-slate-400">
                <User className="h-3.5 w-3.5" aria-hidden="true" />
                {assigneeName ?? <Skeleton className="h-4 w-20" />}
              </span>
              <span className="flex items-center gap-1.5 text-sm text-slate-500 dark:text-slate-400">
                <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Opened {formatDate(matter.opened_at)}</span>
              </span>
              {matter.target_close_at && !matter.closed_at && (
                <span className="text-sm text-slate-500 dark:text-slate-400">
                  Target close {formatDate(matter.target_close_at)}
                </span>
              )}
              {matter.closed_at && (
                <span className="text-sm text-slate-500 dark:text-slate-400">
                  Closed {formatDate(matter.closed_at)}
                </span>
              )}
              <span className="hidden text-sm text-slate-400 sm:inline dark:text-slate-500">
                Updated {formatDate(matter.updated_at)}
              </span>
            </div>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2 pl-11 sm:pl-0">
          <Select
            value={matter.status}
            onValueChange={(value) => void handleStatusChange(value as BackendMatterStatus)}
            disabled={isUpdatingStatus}
          >
            <SelectTrigger aria-label="Matter status" className="h-9 min-w-0 flex-1 sm:w-[160px] sm:flex-none">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {STATUS_OPTIONS.map((status) => (
                <SelectItem key={status} value={status}>
                  {statusLabel(status)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            variant="outline"
            size="sm"
            onClick={() => navigate(`/matters/${matter.id}/edit`)}
            className="h-9"
          >
            <Pencil className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
            Edit
          </Button>
        </div>
      </div>

      <Tabs value={activeTab} onValueChange={setActiveTab} className="space-y-4">
        {/* Five equal columns on a phone so every tab is visible at 320px;
            natural widths from sm up. */}
        <TabsList className="grid h-auto w-full grid-cols-5 gap-0.5 sm:inline-flex sm:w-auto sm:gap-1">
          {MATTER_TABS.map((tab) => (
            <TabsTrigger
              key={tab.value}
              value={tab.value}
              className="min-w-0 px-1 py-1.5 text-xs sm:px-3 sm:text-sm"
            >
              <span className="truncate sm:hidden">{tab.short}</span>
              <span className="hidden sm:inline">{tab.label}</span>
            </TabsTrigger>
          ))}
        </TabsList>

        <TabsContent value="tasks">
          <MatterTasksSection matterId={matter.id} members={members} />
        </TabsContent>

        <TabsContent value="documents">
          <Card className="shadow-sm">
            <CardContent className="space-y-4 p-6">
              <div className="flex flex-col gap-3">
                {/* ── Folder status + title row ── */}
                <div className="flex flex-wrap items-center gap-2">
                  <div className="flex items-center gap-2">
                    <FileText className="h-4 w-4 text-slate-500" />
                    <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">
                      Documents
                    </h3>
                  </div>
                  {matter.drive_folder_id ? (
                    <div className="flex items-center gap-1.5">
                      <Badge className="text-xs border border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/20 dark:text-emerald-300">
                        Drive folder linked
                      </Badge>
                      {matter.drive_folder_url && (
                        <a
                          href={matter.drive_folder_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          aria-label="Open the matter's Drive folder"
                          className="text-slate-400 hover:text-emerald-600"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                      )}
                    </div>
                  ) : null}
                </div>

                {/* Documents live in the firm's own Google Drive. Without it,
                    say so plainly instead of offering buttons that fail. */}
                {googleConnected === false && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 dark:border-amber-900 dark:bg-amber-950/20">
                    <div className="flex items-start gap-3">
                      <HardDrive className="mt-0.5 h-5 w-5 shrink-0 text-amber-700 dark:text-amber-300" aria-hidden="true" />
                      <div className="min-w-0 space-y-2">
                        <p className="text-sm font-medium text-amber-900 dark:text-amber-200">
                          Connect Google Drive to keep documents for this matter
                        </p>
                        <p className="text-sm text-amber-800 dark:text-amber-300">
                          Lawmate saves each matter&apos;s files in a folder in your firm&apos;s own Google Drive, so client
                          documents stay in your account.
                          {isAdmin ? '' : ' Ask an admin in your firm to connect it.'}
                        </p>
                        {isAdmin && (
                          <Button
                            size="sm"
                            className="h-8 bg-emerald-600 text-xs text-white hover:bg-emerald-700"
                            onClick={() => navigate('/admin/integrations')}
                          >
                            Connect Google Drive
                          </Button>
                        )}
                      </div>
                    </div>
                  </div>
                )}

                {/* ── Toolbar ── */}
                {googleConnected !== false && (
                <div className="flex flex-wrap gap-2">
                  {/* On mobile: collapse secondary actions into a dropdown */}
                  {/* Linking an existing Drive folder needs full Drive access, which
                      Lawmate no longer asks for (drive.file only): new matters get a
                      folder Lawmate creates. Already-linked matters keep Manage Folder. */}
                  {matter.drive_folder_id && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setIsLinkFolderDialogOpen(true)}
                    className={cn(
                      'h-8 text-xs',
                      matter.drive_folder_id
                        ? 'border-emerald-200 text-emerald-700 hover:bg-emerald-50 dark:border-emerald-800 dark:text-emerald-300 dark:hover:bg-emerald-950/20'
                        : ''
                    )}
                  >
                    <FolderOpen className="mr-1.5 h-3.5 w-3.5" />
                    {matter.drive_folder_id ? 'Manage Folder' : 'Link Drive Folder'}
                  </Button>
                  )}
                  {!matter.drive_folder_id && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-8 text-xs border-emerald-200 text-emerald-700 hover:bg-emerald-50 dark:border-emerald-800 dark:text-emerald-300 dark:hover:bg-emerald-950/20"
                      disabled={isCreatingFolder}
                      onClick={() => void handleCreateFolder()}
                    >
                      {isCreatingFolder ? (
                        <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Plus className="mr-1.5 h-3.5 w-3.5" />
                      )}
                      Create Drive Folder
                    </Button>
                  )}
                  {matter.drive_folder_id && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-8 text-xs"
                      disabled={isSyncingFolder}
                      onClick={() => void handleSyncFolder()}
                    >
                      <RefreshCw className={cn('mr-1.5 h-3.5 w-3.5', isSyncingFolder && 'animate-spin')} />
                      Sync Files
                    </Button>
                  )}
                  {/* Secondary actions: hidden on mobile, visible sm+ */}
                  <TooltipProvider delayDuration={200}>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <span className="hidden sm:inline-flex">
                          <Button
                            variant="outline"
                            size="sm"
                            className="h-8 text-xs"
                            disabled={googleConnected === null}
                            onClick={() => setIsDriveFilesDialogOpen(true)}
                          >
                            <ExternalLink className="mr-1.5 h-3.5 w-3.5" />
                            Browse Drive
                          </Button>
                        </span>
                      </TooltipTrigger>
                      {googleConnected === null && (
                        <TooltipContent className="text-xs">
                          Checking the Google Drive connection
                        </TooltipContent>
                      )}
                    </Tooltip>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <span className="hidden sm:inline-flex">
                          <Button
                            variant="outline"
                            size="sm"
                            className="h-8 text-xs"
                            disabled={googleConnected === null}
                            onClick={() => setIsGenerateDialogOpen(true)}
                          >
                            <Wand2 className="mr-1.5 h-3.5 w-3.5" />
                            From Template
                          </Button>
                        </span>
                      </TooltipTrigger>
                      {googleConnected === null && (
                        <TooltipContent className="text-xs">
                          Checking the Google Drive connection
                        </TooltipContent>
                      )}
                    </Tooltip>
                  </TooltipProvider>
                  <Button variant="outline" size="sm" className="hidden sm:flex h-8 text-xs" onClick={() => setIsLinkDialogOpen(true)}>
                    <Plus className="mr-1.5 h-3.5 w-3.5" />
                    Link by ID
                  </Button>
                  <Button
                    size="sm"
                    onClick={() => setIsUploadDialogOpen(true)}
                    className="bg-emerald-600 text-white hover:bg-emerald-700 h-8 text-xs"
                  >
                    <Upload className="mr-1.5 h-3.5 w-3.5" />
                    Upload
                  </Button>
                  {/* Mobile overflow menu for secondary actions */}
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="outline" size="sm" aria-label="More document actions" className="sm:hidden h-8 text-xs">
                        <MoreHorizontal className="h-3.5 w-3.5" />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-44">
                      <DropdownMenuItem disabled={googleConnected === null} onClick={() => setIsDriveFilesDialogOpen(true)}>
                        <ExternalLink className="mr-2 h-4 w-4" /> Browse Drive
                      </DropdownMenuItem>
                      <DropdownMenuItem disabled={googleConnected === null} onClick={() => setIsGenerateDialogOpen(true)}>
                        <Wand2 className="mr-2 h-4 w-4" /> From Template
                      </DropdownMenuItem>
                      <DropdownMenuItem onClick={() => setIsLinkDialogOpen(true)}>
                        <Plus className="mr-2 h-4 w-4" /> Link by ID
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </div>
                )}
              </div>

              {documentsLoading ? (
                <ListSkeleton rows={2} label="Loading documents" />
              ) : documentsError ? (
                <p className="text-sm text-slate-500 dark:text-slate-400">{documentsError}</p>
              ) : documents.length === 0 ? (
                googleConnected === false ? null : (
                  <p className="text-sm text-slate-500 dark:text-slate-400">
                    No documents for this matter yet. Use Upload to add the first one.
                  </p>
                )
              ) : (
                <div className="space-y-3">
                  {documents.map((document) => {
                    const isExpanded = expandedDocumentId === document.id;
                    const latestVersion =
                      [...document.versions].sort((a, b) => b.version_number - a.version_number)[0];

                    return (
                      <Collapsible
                        key={document.id}
                        open={isExpanded}
                        onOpenChange={() => void handleExpandDocument(document.id)}
                      >
                        <div className="rounded-lg border border-slate-100 p-4 dark:border-slate-800">
                          <div className="flex flex-col gap-3">
                            <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                              <div className="min-w-0">
                                <p className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                                  {document.name}
                                </p>
                                <div className="mt-1.5 flex flex-wrap items-center gap-2">
                                  <Badge variant="outline" className="border text-xs">
                                    {documentTypeLabel(document.doc_type)}
                                  </Badge>
                                  <Badge
                                    variant="outline"
                                    className={cn(
                                      'border text-xs',
                                      documentStatusBadgeClass(document.status)
                                    )}
                                  >
                                    {documentStatusLabel(document.status)}
                                  </Badge>
                                  <span className="text-xs text-slate-400">v{document.current_version}</span>
                                  <span className="text-xs text-slate-400">
                                    {document.versions.length} version{document.versions.length === 1 ? '' : 's'}
                                  </span>
                                </div>
                              </div>
                              <div className="flex flex-wrap items-center gap-2">
                                <Select
                                  value={document.status}
                                  onValueChange={(value) =>
                                    void handleDocumentStatusChange(
                                      document,
                                      value as BackendDocumentStatus
                                    )
                                  }
                                  disabled={updatingDocumentId === document.id}
                                >
                                  <SelectTrigger aria-label={`Status of ${document.name}`} className="h-8 w-36 sm:w-[170px]">
                                    <SelectValue />
                                  </SelectTrigger>
                                  <SelectContent>
                                    {DOCUMENT_STATUS_OPTIONS.map((status) => (
                                      <SelectItem key={status} value={status}>
                                        {documentStatusLabel(status)}
                                      </SelectItem>
                                    ))}
                                  </SelectContent>
                                </Select>
                                {document.drive_url && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() =>
                                      window.open(document.drive_url || '', '_blank', 'noopener,noreferrer')
                                    }
                                  >
                                    <ExternalLink className="mr-1.5 h-3.5 w-3.5" />
                                    Open
                                  </Button>
                                )}
                                <Button
                                  variant="outline"
                                  size="sm"
                                  onClick={() => setSelectedDocumentForVersion(document)}
                                >
                                  <FilePlus2 className="mr-1.5 h-3.5 w-3.5" />
                                  Add Version
                                </Button>
                                <Button
                                  variant="outline"
                                  size="sm"
                                  className="text-red-600 hover:bg-red-50 hover:text-red-700"
                                  onClick={() => setPendingDeleteDocument(document)}
                                >
                                  <Trash2 className="mr-1.5 h-3.5 w-3.5" />
                                  Remove
                                </Button>
                              </div>
                            </div>

                            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400">
                              <span>Added {formatDateTime(document.added_at)}</span>
                              <span>Updated {formatDateTime(document.updated_at)}</span>
                              {latestVersion?.label && <span>Latest label: {latestVersion.label}</span>}
                            </div>

                            <CollapsibleTrigger asChild>
                              <Button variant="ghost" size="sm" className="w-fit px-0 text-slate-500">
                                <ChevronDown
                                  className={cn(
                                    'mr-1.5 h-4 w-4 transition-transform',
                                    isExpanded && 'rotate-180'
                                  )}
                                />
                                {isExpanded ? 'Hide version history' : 'Show version history'}
                              </Button>
                            </CollapsibleTrigger>

                            <CollapsibleContent className="space-y-3 pt-2">
                              {document.versions.length === 0 ? (
                                <p className="text-sm text-slate-500">No version history available yet.</p>
                              ) : (
                                [...document.versions]
                                  .sort((a, b) => b.version_number - a.version_number)
                                  .map((version: BackendDocumentVersion) => (
                                    <div
                                      key={version.id}
                                      className="flex flex-col gap-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-900"
                                    >
                                      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                                        <div>
                                          <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                                            Version {version.version_number}
                                          </p>
                                          <p className="text-xs text-slate-500">
                                            Uploaded {formatDateTime(version.uploaded_at)}
                                          </p>
                                        </div>
                                        <div className="flex flex-wrap gap-2">
                                          {version.label && (
                                            <Badge variant="outline" className="text-xs">
                                              {version.label}
                                            </Badge>
                                          )}
                                          <Button
                                            variant="outline"
                                            size="sm"
                                            onClick={() =>
                                              window.open(version.drive_url, '_blank', 'noopener,noreferrer')
                                            }
                                          >
                                            <ExternalLink className="mr-1.5 h-3.5 w-3.5" />
                                            Open Version
                                          </Button>
                                        </div>
                                      </div>
                                      {version.notes && (
                                        <p className="text-sm text-slate-600 dark:text-slate-400">
                                          {version.notes}
                                        </p>
                                      )}
                                    </div>
                                  ))
                              )}
                            </CollapsibleContent>
                          </div>
                        </div>
                      </Collapsible>
                    );
                  })}
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="notes">
          <MatterNotesSection matterId={matter.id} />
        </TabsContent>

        <TabsContent value="events">
          <MatterEventsSection matterId={matter.id} onEventsChange={setEvents} />
        </TabsContent>

        <TabsContent value="billing">
          <MatterBillingSection
            matterId={matter.id}
            client={matter.client ? { id: matter.client_id, name: matter.client.name } : null}
          />
        </TabsContent>
      </Tabs>

      <DocumentFormDialog
        open={isLinkDialogOpen}
        onOpenChange={setIsLinkDialogOpen}
        matterId={matter.id}
        onSave={handleDocumentSaved}
      />

      <UploadDocumentDialog
        open={isUploadDialogOpen}
        onOpenChange={setIsUploadDialogOpen}
        matterId={matter.id}
        onUploaded={(doc) => {
          upsertDocument(doc);
          setDocumentsError(null);
        }}
      />

      <LinkDriveFolderDialog
        open={isLinkFolderDialogOpen}
        onOpenChange={setIsLinkFolderDialogOpen}
        matterId={matter.id}
        existingFolderId={matter.drive_folder_id}
        existingFolderUrl={matter.drive_folder_url}
        onLinked={async (info) => {
          // Update the matter record with the new folder ID + URL
          setMatter((prev) => prev ? {
            ...prev,
            drive_folder_id: info.folder_id,
            drive_folder_url: info.folder_url,
          } : prev);
          // Reload documents to show anything that was imported
          if (info.imported_count > 0) {
            const updated = await listDocuments(matter.id);
            setDocuments(updated);
            toast.success(
              `Folder linked — ${info.imported_count} document${info.imported_count !== 1 ? 's' : ''} imported.`
            );
          } else {
            toast.success('Drive folder linked successfully.');
          }
        }}
      />

      <GenerateTemplateDialog
        open={isGenerateDialogOpen}
        onOpenChange={setIsGenerateDialogOpen}
        matterId={matter.id}
        onSaved={handleDocumentSaved}
      />

      <DriveFilesDialog
        open={isDriveFilesDialogOpen}
        onOpenChange={setIsDriveFilesDialogOpen}
        matterId={matter.id}
      />

      <AddVersionDialog
        open={!!selectedDocumentForVersion}
        onOpenChange={(open) => {
          if (!open) {
            setSelectedDocumentForVersion(null);
          }
        }}
        matterId={matter.id}
        document={selectedDocumentForVersion}
        onSaved={(document) => {
          upsertDocument(document);
          setSelectedDocumentForVersion(null);
        }}
      />

      <AlertDialog
        open={!!pendingDeleteDocument}
        onOpenChange={(open) => {
          if (!open) {
            setPendingDeleteDocument(null);
          }
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove Document</AlertDialogTitle>
            <AlertDialogDescription>
              {pendingDeleteDocument
                ? `Remove "${pendingDeleteDocument.name}" from this matter? The backend keeps the Drive file, but it will no longer appear in the matter document list.`
                : 'Remove this document from the matter?'}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={isDeletingDocument}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => void handleDeleteDocument()}
              disabled={isDeletingDocument}
              className="bg-red-600 hover:bg-red-700"
            >
              {isDeletingDocument ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Removing...
                </>
              ) : (
                'Remove'
              )}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

export default MatterDetailPage;
