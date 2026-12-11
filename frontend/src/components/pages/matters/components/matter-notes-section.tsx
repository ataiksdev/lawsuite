'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Loader2, NotebookPen, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { toast } from 'sonner';

import { cn } from '@/lib/utils';
import { handleApiError } from '@/lib/error-utils';
import { formatFirmDateTime } from '@/lib/datetime';
import { listCalendarEvents, type BackendCalendarEvent } from '@/lib/api/calendar';
import { listNotes, createNote, deleteNote, type BackendNote, type NoteType } from '@/lib/api/notes';

import { SvgSketchpad } from '@/components/shared/svg-sketchpad';
import { ListSkeleton } from '@/components/shared/list-skeleton';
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Textarea } from '@/components/ui/textarea';

const NOTE_TYPE_LABELS: Record<NoteType, string> = {
  typed: 'Typed',
  handwritten: 'Handwritten',
  mixed: 'Typed and handwritten',
};

const EMPTY_FORM = { title: '', body: '', svg_content: '', event_id: 'none' };

function svgDataUrl(svg: string) {
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

export function MatterNotesSection({ matterId }: { matterId: string }) {
  const [notes, setNotes] = useState<BackendNote[]>([]);
  const [events, setEvents] = useState<BackendCalendarEvent[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<BackendNote | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);

  const eventTitleById = useMemo(() => new Map(events.map((event) => [event.id, event.title])), [events]);

  const loadNotes = async (silent = false) => {
    if (silent) setIsRefreshing(true);
    else setIsLoading(true);
    try {
      const [noteList, eventList] = await Promise.all([
        listNotes({ matter_id: matterId }),
        listCalendarEvents({ matter_id: matterId }),
      ]);
      setNotes(noteList);
      setEvents(eventList.items);
    } catch (error) {
      handleApiError(error, 'Unable to load matter notes.');
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  };

  useEffect(() => {
    void loadNotes();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matterId]);

  const openForm = () => {
    setForm(EMPTY_FORM);
    setFormOpen(true);
  };

  const canSave = !!form.title.trim() && (!!form.body.trim() || !!form.svg_content.trim());

  const handleCreate = async () => {
    if (!canSave) return;
    setSaving(true);
    try {
      const created = await createNote({
        title: form.title.trim(),
        body: form.body.trim() || undefined,
        svg_content: form.svg_content.trim() || undefined,
        matter_id: matterId,
        event_id: form.event_id !== 'none' ? form.event_id : undefined,
      });
      setNotes((current) => [created, ...current]);
      setForm(EMPTY_FORM);
      setFormOpen(false);
      toast.success('Note saved.');
    } catch (error) {
      handleApiError(error, 'Unable to save matter note.');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (note: BackendNote) => {
    setDeletingId(note.id);
    try {
      await deleteNote(note.id);
      setNotes((current) => current.filter((item) => item.id !== note.id));
      toast.success('Note deleted.');
      setPendingDelete(null);
    } catch (error) {
      handleApiError(error, 'Unable to delete note.');
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <Card className="shadow-sm lg:col-span-2">
      <CardContent className="space-y-4 p-4 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <NotebookPen className="h-4 w-4 text-slate-500" aria-hidden="true" />
            <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">
              Notes
            </h3>
            {!isLoading && <Badge variant="outline">{notes.length}</Badge>}
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="icon"
              variant="outline"
              className="h-8 w-8"
              aria-label="Refresh notes"
              onClick={() => void loadNotes(true)}
              disabled={isRefreshing}
            >
              <RefreshCw className={cn('h-3.5 w-3.5', isRefreshing && 'animate-spin')} />
            </Button>
            <Button size="sm" className="h-8 bg-emerald-600 text-xs text-white hover:bg-emerald-700" onClick={openForm}>
              <Plus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
              Add note
            </Button>
          </div>
        </div>

        {isLoading ? (
          <ListSkeleton rows={2} label="Loading notes" />
        ) : notes.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center dark:border-slate-800">
            <p className="text-sm text-slate-500">No notes for this matter yet.</p>
            <Button size="sm" variant="outline" className="mt-3 h-8 text-xs" onClick={openForm}>
              Add note
            </Button>
          </div>
        ) : (
          <div className="space-y-3">
            {notes.map((note) => (
              <div key={note.id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
                <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-semibold text-slate-900 dark:text-slate-100">{note.title}</p>
                      <Badge variant="outline">{NOTE_TYPE_LABELS[note.note_type] ?? note.note_type}</Badge>
                      {note.event_id && (
                        <Badge variant="outline">For: {eventTitleById.get(note.event_id) ?? 'a court date'}</Badge>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-slate-500">
                      {note.author_name} · Updated {formatFirmDateTime(note.updated_at)}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-8 self-start text-xs text-red-600 hover:bg-red-50 dark:hover:bg-red-950/30"
                    onClick={() => setPendingDelete(note)}
                    disabled={deletingId === note.id}
                  >
                    <Trash2 className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                    Delete
                  </Button>
                </div>
                {note.body && (
                  <p className="mt-3 whitespace-pre-wrap text-sm text-slate-600 dark:text-slate-400">{note.body}</p>
                )}
                {note.svg_content && (
                  <div className="mt-3 rounded-lg border bg-white p-2">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      alt={`Handwritten note: ${note.title}`}
                      className="max-h-48 w-full object-contain"
                      src={svgDataUrl(note.svg_content)}
                    />
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </CardContent>

      <Dialog open={formOpen} onOpenChange={setFormOpen}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[600px]">
          <DialogHeader>
            <DialogTitle>Add note</DialogTitle>
            <DialogDescription>Type it, or write it by hand on the pad.</DialogDescription>
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              void handleCreate();
            }}
          >
            <div className="space-y-2">
              <Label htmlFor="note-title">Title</Label>
              <Input
                id="note-title"
                value={form.title}
                onChange={(event) => setForm((current) => ({ ...current, title: event.target.value }))}
                placeholder="Bench note, strategy note, client call..."
              />
            </div>
            {events.length > 0 && (
              <div className="space-y-2">
                <Label htmlFor="note-event">For a court date or event (optional)</Label>
                <Select value={form.event_id} onValueChange={(value) => setForm((current) => ({ ...current, event_id: value }))}>
                  <SelectTrigger id="note-event">
                    <SelectValue placeholder="Not linked" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">Not linked</SelectItem>
                    {events.map((event) => (
                      <SelectItem key={event.id} value={event.id}>
                        {event.title}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <Tabs defaultValue="typed" className="space-y-3">
              <TabsList className="grid w-full grid-cols-2">
                <TabsTrigger value="typed">Type</TabsTrigger>
                <TabsTrigger value="handwritten">Write by hand</TabsTrigger>
              </TabsList>
              <TabsContent value="typed" className="space-y-2">
                <Label htmlFor="note-body" className="sr-only">
                  Note
                </Label>
                <Textarea
                  id="note-body"
                  value={form.body}
                  onChange={(event) => setForm((current) => ({ ...current, body: event.target.value }))}
                  rows={6}
                  placeholder="Type the note here"
                />
              </TabsContent>
              <TabsContent value="handwritten" className="space-y-2">
                <SvgSketchpad
                  value={form.svg_content}
                  onChange={(value) => setForm((current) => ({ ...current, svg_content: value }))}
                />
              </TabsContent>
            </Tabs>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setFormOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving || !canSave} className="bg-emerald-600 text-white hover:bg-emerald-700">
                {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
                Save note
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={!!pendingDelete} onOpenChange={(open) => !open && setPendingDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this note?</AlertDialogTitle>
            <AlertDialogDescription>
              {pendingDelete ? `"${pendingDelete.title}" will be deleted for everyone in your firm.` : ''}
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

export default MatterNotesSection;
