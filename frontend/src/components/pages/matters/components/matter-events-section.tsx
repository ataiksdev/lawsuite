'use client';

import React, { useEffect, useState } from 'react';
import { CalendarDays, ExternalLink, Loader2, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { toast } from 'sonner';

import { cn } from '@/lib/utils';
import { handleApiError } from '@/lib/error-utils';
import { firmLocalInputToIso, firmTimeZoneLabel, formatFirmDateTime } from '@/lib/datetime';
import {
  createMatterEvent,
  deleteMatterEvent,
  listCalendarEvents,
  syncMatterEventToGoogle,
  type BackendCalendarEvent,
  type BackendCalendarEventType,
} from '@/lib/api/calendar';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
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
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { ListSkeleton } from '@/components/shared/list-skeleton';

const EVENT_LABELS: Record<BackendCalendarEventType, string> = {
  court_date: 'Court date',
  deadline: 'Deadline',
  meeting: 'Meeting',
  reminder: 'Reminder',
  other: 'Other',
};

function eventStyle(type: BackendCalendarEventType) {
  switch (type) {
    case 'court_date':
      return 'border-stone-300 bg-stone-100 text-stone-800 dark:border-stone-600 dark:bg-stone-800/60 dark:text-stone-200';
    case 'deadline':
      return 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-300';
    case 'meeting':
      return 'border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-800 dark:bg-blue-950/30 dark:text-blue-300';
    case 'reminder':
      return 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/30 dark:text-emerald-300';
    default:
      return 'border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300';
  }
}

const EMPTY_FORM = {
  title: '',
  event_type: 'court_date' as BackendCalendarEventType,
  starts_at: '',
  ends_at: '',
  location: '',
  description: '',
};

function sortByStart(list: BackendCalendarEvent[]) {
  return [...list].sort((a, b) => +new Date(a.starts_at) - +new Date(b.starts_at));
}

export function MatterEventsSection({
  matterId,
  onEventsChange,
}: {
  matterId: string;
  /** Lets the matter header keep its "next court date" in step with this list. */
  onEventsChange?: (events: BackendCalendarEvent[]) => void;
}) {
  const [events, setEvents] = useState<BackendCalendarEvent[]>([]);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [syncingId, setSyncingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<BackendCalendarEvent | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);

  // Only report once the list has really loaded, so the header never sees a blank list.
  useEffect(() => {
    if (hasLoaded) onEventsChange?.(events);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events, hasLoaded]);

  const loadEvents = async (silent = false) => {
    if (silent) setIsRefreshing(true);
    else setIsLoading(true);
    try {
      const response = await listCalendarEvents({ matter_id: matterId });
      setEvents(sortByStart(response.items));
      setHasLoaded(true);
    } catch (error) {
      handleApiError(error, 'Unable to load matter events.');
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  };

  useEffect(() => {
    void loadEvents();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matterId]);

  const openForm = (eventType: BackendCalendarEventType = 'court_date') => {
    setForm({ ...EMPTY_FORM, event_type: eventType });
    setFormOpen(true);
  };

  const handleCreate = async () => {
    if (!form.title.trim() || !form.starts_at) return;
    setSaving(true);
    try {
      const created = await createMatterEvent(matterId, {
        title: form.title.trim(),
        event_type: form.event_type,
        // What the user types is the firm's wall-clock time, not the device's.
        starts_at: firmLocalInputToIso(form.starts_at),
        ends_at: form.ends_at ? firmLocalInputToIso(form.ends_at) : undefined,
        location: form.location.trim() || undefined,
        description: form.description.trim() || undefined,
      });
      setEvents((current) => sortByStart([...current, created]));
      setForm(EMPTY_FORM);
      setFormOpen(false);
      toast.success(`${EVENT_LABELS[created.event_type]} added.`);
    } catch (error) {
      handleApiError(error, 'Unable to create matter event.');
    } finally {
      setSaving(false);
    }
  };

  const handleSync = async (event: BackendCalendarEvent) => {
    setSyncingId(event.id);
    try {
      const updated = await syncMatterEventToGoogle(matterId, event.id);
      setEvents((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      toast.success('Event pushed to Google Calendar.');
    } catch (error) {
      handleApiError(error, 'Unable to push event to Google Calendar.');
    } finally {
      setSyncingId(null);
    }
  };

  const handleDelete = async (event: BackendCalendarEvent) => {
    setDeletingId(event.id);
    try {
      await deleteMatterEvent(matterId, event.id);
      setEvents((current) => current.filter((item) => item.id !== event.id));
      toast.success('Event removed.');
      setPendingDelete(null);
    } catch (error) {
      handleApiError(error, 'Unable to remove event.');
    } finally {
      setDeletingId(null);
    }
  };

  const now = Date.now();
  const upcoming = events.filter((event) => new Date(event.starts_at).getTime() >= now);
  const past = events.filter((event) => new Date(event.starts_at).getTime() < now).reverse();

  const renderEvent = (event: BackendCalendarEvent, isPast = false) => (
    <div
      key={event.id}
      className={cn('rounded-xl border border-slate-200 p-4 dark:border-slate-800', isPast && 'opacity-75')}
    >
      <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold text-slate-900 dark:text-slate-100">{event.title}</p>
            <Badge variant="outline" className={cn('border text-xs', eventStyle(event.event_type))}>
              {EVENT_LABELS[event.event_type]}
            </Badge>
          </div>
          <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-300">
            {formatFirmDateTime(event.starts_at)}
            {event.ends_at ? ` to ${formatFirmDateTime(event.ends_at)}` : ''}
          </p>
          {event.location && <p className="mt-1 text-xs text-slate-500">{event.location}</p>}
          {event.description && (
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">{event.description}</p>
          )}
          {event.google_last_error && <p className="mt-2 text-xs text-red-500">{event.google_last_error}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            variant="outline"
            className="h-8 text-xs"
            onClick={() => void handleSync(event)}
            disabled={syncingId === event.id}
          >
            {syncingId === event.id ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : null}
            {event.google_event_url ? 'Update in Google' : 'Push to Google'}
          </Button>
          {event.google_event_url && (
            <Button
              size="sm"
              variant="outline"
              className="h-8 text-xs"
              onClick={() => window.open(event.google_event_url || '', '_blank', 'noopener,noreferrer')}
            >
              <ExternalLink className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
              Open in Google
            </Button>
          )}
          <Button
            size="sm"
            variant="outline"
            className="h-8 text-xs text-red-600 hover:bg-red-50 dark:hover:bg-red-950/30"
            onClick={() => setPendingDelete(event)}
            disabled={deletingId === event.id}
          >
            <Trash2 className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
            Delete
          </Button>
        </div>
      </div>
    </div>
  );

  return (
    <Card className="shadow-sm lg:col-span-2">
      <CardContent className="space-y-4 p-4 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <CalendarDays className="h-4 w-4 text-slate-500" aria-hidden="true" />
            <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">
              Court dates &amp; deadlines
            </h3>
            {!isLoading && <Badge variant="outline">{events.length}</Badge>}
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="icon"
              variant="outline"
              className="h-8 w-8"
              aria-label="Refresh events"
              onClick={() => void loadEvents(true)}
              disabled={isRefreshing}
            >
              <RefreshCw className={cn('h-3.5 w-3.5', isRefreshing && 'animate-spin')} />
            </Button>
            <Button
              size="sm"
              className="h-8 bg-emerald-600 text-xs text-white hover:bg-emerald-700"
              onClick={() => openForm('court_date')}
            >
              <Plus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
              Add court date
            </Button>
          </div>
        </div>

        {isLoading ? (
          <ListSkeleton rows={2} label="Loading court dates" />
        ) : events.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center dark:border-slate-800">
            <p className="text-sm text-slate-500">No court dates or deadlines for this matter yet.</p>
            <div className="mt-3 flex flex-wrap justify-center gap-2">
              <Button size="sm" variant="outline" className="h-8 text-xs" onClick={() => openForm('court_date')}>
                Add court date
              </Button>
              <Button size="sm" variant="outline" className="h-8 text-xs" onClick={() => openForm('deadline')}>
                Add deadline
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-5">
            {upcoming.length > 0 && (
              <section className="space-y-3" aria-label="Upcoming">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Upcoming</h4>
                {upcoming.map((event) => renderEvent(event))}
              </section>
            )}
            {past.length > 0 && (
              <section className="space-y-3" aria-label="Past">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Past</h4>
                {past.map((event) => renderEvent(event, true))}
              </section>
            )}
          </div>
        )}
      </CardContent>

      <Dialog open={formOpen} onOpenChange={setFormOpen}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[560px]">
          <DialogHeader>
            <DialogTitle>Add {EVENT_LABELS[form.event_type].toLowerCase()}</DialogTitle>
            <DialogDescription>Times are in your firm&apos;s time zone ({firmTimeZoneLabel()}).</DialogDescription>
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              void handleCreate();
            }}
          >
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="space-y-2 md:col-span-2">
                <Label htmlFor="event-title">Title</Label>
                <Input
                  id="event-title"
                  value={form.title}
                  onChange={(event) => setForm((current) => ({ ...current, title: event.target.value }))}
                  placeholder="Mention, hearing, filing deadline, client meeting..."
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="event-type">Type</Label>
                <Select
                  value={form.event_type}
                  onValueChange={(value) =>
                    setForm((current) => ({ ...current, event_type: value as BackendCalendarEventType }))
                  }
                >
                  <SelectTrigger id="event-type">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {Object.entries(EVENT_LABELS).map(([value, label]) => (
                      <SelectItem key={value} value={value}>
                        {label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <Label htmlFor="event-location">Location</Label>
                <Input
                  id="event-location"
                  value={form.location}
                  onChange={(event) => setForm((current) => ({ ...current, location: event.target.value }))}
                  placeholder="Court 4, registry, Zoom..."
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="event-starts">Starts</Label>
                <Input
                  id="event-starts"
                  type="datetime-local"
                  value={form.starts_at}
                  onChange={(event) => setForm((current) => ({ ...current, starts_at: event.target.value }))}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="event-ends">Ends (optional)</Label>
                <Input
                  id="event-ends"
                  type="datetime-local"
                  value={form.ends_at}
                  min={form.starts_at || undefined}
                  onChange={(event) => setForm((current) => ({ ...current, ends_at: event.target.value }))}
                />
              </div>
              <div className="space-y-2 md:col-span-2">
                <Label htmlFor="event-description">Notes (optional)</Label>
                <Textarea
                  id="event-description"
                  value={form.description}
                  onChange={(event) => setForm((current) => ({ ...current, description: event.target.value }))}
                  rows={3}
                  placeholder="What the date is for, what to bring"
                />
              </div>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setFormOpen(false)}>
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={saving || !form.title.trim() || !form.starts_at}
                className="bg-emerald-600 text-white hover:bg-emerald-700"
              >
                {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
                Save
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={!!pendingDelete} onOpenChange={(open) => !open && setPendingDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this event?</AlertDialogTitle>
            <AlertDialogDescription>
              {pendingDelete
                ? `"${pendingDelete.title}" on ${formatFirmDateTime(pendingDelete.starts_at)} will be removed from this matter.`
                : ''}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={!!deletingId}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-red-600 hover:bg-red-700"
              disabled={!!deletingId}
              onClick={(event) => {
                event.preventDefault();
                if (pendingDelete) void handleDelete(pendingDelete);
              }}
            >
              {deletingId ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  );
}

export default MatterEventsSection;
