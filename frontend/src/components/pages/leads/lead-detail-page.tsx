'use client';

import React, { useCallback, useEffect, useState } from 'react';
import {
  ArrowLeft,
  Briefcase,
  CheckCircle2,
  Circle,
  Loader2,
  Mail,
  Pencil,
  Phone,
  Plus,
  Trash2,
  UserCheck,
  Users,
} from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { navigate, useRouteParams } from '@/lib/router';
import { handleApiError, extractErrorMessage } from '@/lib/error-utils';
import { useSubscription } from '@/hooks/use-subscription';
import { listClients, type BackendClient, type ClientType } from '@/lib/api/clients';
import { listMembers, type MemberSummary } from '@/lib/api/members';
import type { BackendMatterType } from '@/lib/api/matters';
import {
  addFollowUp,
  convertLead,
  deleteFollowUp,
  deleteLead,
  getLead,
  updateFollowUp,
  updateLead,
  type BackendFollowUp,
  type BackendLeadDetail,
  type LeadStage,
} from '@/lib/api/leads';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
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
import {
  FollowUpDate,
  LeadsGate,
  MATTER_TYPE_OPTIONS,
  OPEN_STAGES,
  SourceBadge,
  StageBadge,
  formatDay,
  matterTypeLabel,
  stageLabel,
  todayIso,
} from './lead-shared';

const NONE = '__none__';

function DetailRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[120px_1fr] gap-3 py-2 text-sm">
      <span className="text-slate-500 dark:text-slate-400">{label}</span>
      <span className="min-w-0 break-words text-slate-900 dark:text-slate-100">{children}</span>
    </div>
  );
}

export function LeadDetailPage() {
  const { canUseLeads, isLoading: subLoading } = useSubscription();
  const { id: leadId } = useRouteParams();

  const [lead, setLead] = useState<BackendLeadDetail | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [members, setMembers] = useState<MemberSummary[]>([]);

  const [newDueOn, setNewDueOn] = useState(todayIso());
  const [newNote, setNewNote] = useState('');
  const [addingFollowUp, setAddingFollowUp] = useState(false);
  const [busyFollowUp, setBusyFollowUp] = useState<string | null>(null);

  const [stageSaving, setStageSaving] = useState(false);
  const [lostOpen, setLostOpen] = useState(false);
  const [lostReason, setLostReason] = useState('');

  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const [convertOpen, setConvertOpen] = useState(false);

  const load = useCallback(async () => {
    if (!leadId) return;
    setLoadError(null);
    try {
      setLead(await getLead(leadId));
    } catch (err) {
      setLoadError(extractErrorMessage(err, 'Unable to load this lead.'));
    } finally {
      setIsLoading(false);
    }
  }, [leadId]);

  useEffect(() => {
    if (subLoading || !canUseLeads) return;
    void load();
    listMembers()
      .then((list) => setMembers(list.filter((m) => m.is_active && m.role !== 'viewer')))
      .catch(() => setMembers([]));
  }, [subLoading, canUseLeads, load]);

  const changeStage = async (stage: LeadStage, reason?: string) => {
    if (!lead) return;
    setStageSaving(true);
    try {
      const updated = await updateLead(lead.id, { stage, lost_reason: stage === 'lost' ? reason || null : null });
      setLead((current) => (current ? { ...current, ...updated } : current));
      toast.success(`Moved to ${stageLabel(stage)}.`);
    } catch (err) {
      handleApiError(err, 'Unable to change the stage.');
    } finally {
      setStageSaving(false);
    }
  };

  const onStageSelect = (value: string) => {
    const stage = value as LeadStage;
    if (!lead || stage === lead.stage) return;
    if (stage === 'lost') {
      setLostReason('');
      setLostOpen(true);
      return;
    }
    void changeStage(stage);
  };

  const submitFollowUp = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!lead || !newDueOn || !newNote.trim()) return;
    setAddingFollowUp(true);
    try {
      await addFollowUp(lead.id, { due_on: newDueOn, note: newNote.trim() });
      setNewNote('');
      await load();
    } catch (err) {
      handleApiError(err, 'Unable to add the follow-up.');
    } finally {
      setAddingFollowUp(false);
    }
  };

  const toggleFollowUp = async (followUp: BackendFollowUp) => {
    if (!lead) return;
    setBusyFollowUp(followUp.id);
    try {
      await updateFollowUp(lead.id, followUp.id, { completed: !followUp.completed_at });
      await load();
    } catch (err) {
      handleApiError(err, 'Unable to update the follow-up.');
    } finally {
      setBusyFollowUp(null);
    }
  };

  const removeFollowUp = async (followUp: BackendFollowUp) => {
    if (!lead) return;
    setBusyFollowUp(followUp.id);
    try {
      await deleteFollowUp(lead.id, followUp.id);
      await load();
    } catch (err) {
      handleApiError(err, 'Unable to delete the follow-up.');
    } finally {
      setBusyFollowUp(null);
    }
  };

  const handleDelete = async () => {
    if (!lead) return;
    setDeleting(true);
    try {
      await deleteLead(lead.id);
      toast.success(`${lead.name} has been deleted.`);
      navigate('/leads');
    } catch (err) {
      handleApiError(err, 'Unable to delete this lead.');
      setDeleting(false);
    }
  };

  if (subLoading || (isLoading && !loadError)) {
    if (!subLoading && !canUseLeads) return <LeadsGate />;
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="h-6 w-6 animate-spin text-emerald-600" />
      </div>
    );
  }
  if (!canUseLeads) return <LeadsGate />;
  if (loadError || !lead) {
    return (
      <Card className="mx-auto max-w-2xl shadow-sm">
        <CardContent className="space-y-4 py-8">
          <p className="text-sm text-slate-600 dark:text-slate-400">{loadError ?? 'This lead could not be found.'}</p>
          <Button variant="outline" onClick={() => navigate('/leads')}>Back to Leads</Button>
        </CardContent>
      </Card>
    );
  }

  const converted = Boolean(lead.converted_at);
  const openFollowUps = lead.follow_ups.filter((f) => !f.completed_at);
  const doneFollowUps = lead.follow_ups.filter((f) => f.completed_at);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-4">
          <Button
            variant="ghost"
            size="icon"
            aria-label="Back to leads"
            onClick={() => navigate('/leads')}
            className="h-9 w-9 text-slate-500 hover:text-slate-700"
          >
            <ArrowLeft className="h-5 w-5" />
          </Button>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="page-title">{lead.name}</h1>
              <StageBadge stage={lead.stage} />
            </div>
            <p className="page-description">{lead.company || 'Individual'}</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2 pl-13 sm:pl-0">
          {!converted && lead.stage !== 'lost' && (
            <Button onClick={() => setConvertOpen(true)} className="bg-emerald-600 text-white hover:bg-emerald-700">
              <UserCheck className="mr-2 h-4 w-4" />
              Convert to Client
            </Button>
          )}
          <Button variant="outline" onClick={() => navigate(`/leads/${lead.id}/edit`)}>
            <Pencil className="mr-2 h-4 w-4" />
            Edit
          </Button>
          <Button
            variant="outline"
            className="text-red-600 hover:text-red-700"
            onClick={() => setDeleteOpen(true)}
            aria-label="Delete lead"
          >
            <Trash2 className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {converted && (
        <Card className="border-emerald-200 bg-emerald-50/60 dark:border-emerald-900 dark:bg-emerald-950/30">
          <CardContent className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-sm text-emerald-800 dark:text-emerald-300">
              Won on {formatDay(lead.converted_at!.slice(0, 10))}. This lead is now a client.
            </p>
            <div className="flex flex-wrap gap-2">
              {lead.client_id && (
                <Button size="sm" variant="outline" onClick={() => navigate(`/clients/${lead.client_id}`)}>
                  <Users className="mr-2 h-4 w-4" /> Open Client
                </Button>
              )}
              {lead.matter_id && (
                <Button size="sm" variant="outline" onClick={() => navigate(`/matters/${lead.matter_id}`)}>
                  <Briefcase className="mr-2 h-4 w-4" /> Open Intake Matter
                </Button>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_1.2fr]">
        <Card className="shadow-sm">
          <CardHeader className="pb-2">
            <CardTitle className="text-base font-semibold">Details</CardTitle>
          </CardHeader>
          <CardContent className="divide-y divide-slate-100 dark:divide-slate-800">
            <DetailRow label="Stage">
              {converted ? (
                <StageBadge stage={lead.stage} />
              ) : (
                <Select value={lead.stage} onValueChange={onStageSelect} disabled={stageSaving}>
                  <SelectTrigger className="h-8 w-[200px]" aria-label="Stage">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {[...OPEN_STAGES, 'lost' as LeadStage].map((s) => (
                      <SelectItem key={s} value={s}>{stageLabel(s)}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </DetailRow>
            {lead.stage === 'lost' && lead.lost_reason && <DetailRow label="Why lost">{lead.lost_reason}</DetailRow>}
            <DetailRow label="Source">
              <SourceBadge source={lead.source} referredBy={lead.referred_by} />
              {lead.source_detail && <span className="mt-1 block text-xs text-slate-500">{lead.source_detail}</span>}
            </DetailRow>
            <DetailRow label="Email">
              {lead.email ? (
                <a href={`mailto:${lead.email}`} className="inline-flex items-center gap-1.5 text-emerald-700 hover:underline dark:text-emerald-400">
                  <Mail className="h-3.5 w-3.5" /> {lead.email}
                </a>
              ) : '—'}
            </DetailRow>
            <DetailRow label="Phone">
              {lead.phone ? (
                <a href={`tel:${lead.phone}`} className="inline-flex items-center gap-1.5 text-emerald-700 hover:underline dark:text-emerald-400">
                  <Phone className="h-3.5 w-3.5" /> {lead.phone}
                </a>
              ) : '—'}
            </DetailRow>
            <DetailRow label="Area of law">{lead.matter_type ? matterTypeLabel(lead.matter_type) : 'Not sure yet'}</DetailRow>
            <DetailRow label="Owner">{lead.assignee_name || 'Unassigned'}</DetailRow>
            <DetailRow label="Added">{formatDay(lead.created_at.slice(0, 10))}</DetailRow>
            {lead.notes && (
              <div className="py-3 text-sm">
                <p className="mb-1 text-slate-500 dark:text-slate-400">Notes</p>
                <p className="whitespace-pre-wrap text-slate-900 dark:text-slate-100">{lead.notes}</p>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="shadow-sm">
          <CardHeader className="pb-2">
            <CardTitle className="text-base font-semibold">Follow-ups</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <form onSubmit={submitFollowUp} className="flex flex-col gap-2 sm:flex-row">
              <Input
                type="date"
                value={newDueOn}
                onChange={(e) => setNewDueOn(e.target.value)}
                className="h-9 sm:w-[160px]"
                aria-label="Follow-up date"
              />
              <Input
                value={newNote}
                onChange={(e) => setNewNote(e.target.value)}
                placeholder="e.g. Call to book the consultation"
                maxLength={500}
                className="h-9 flex-1"
                aria-label="What to do"
              />
              <Button
                type="submit"
                size="sm"
                className="h-9 bg-emerald-600 text-white hover:bg-emerald-700"
                disabled={addingFollowUp || !newDueOn || !newNote.trim()}
              >
                {addingFollowUp ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="mr-1 h-4 w-4" />}
                Add
              </Button>
            </form>

            {openFollowUps.length === 0 && doneFollowUps.length === 0 && (
              <p className="py-4 text-center text-sm text-slate-400">No follow-ups yet.</p>
            )}

            <ul className="space-y-1">
              {[...openFollowUps, ...doneFollowUps].map((f) => {
                const done = Boolean(f.completed_at);
                return (
                  <li
                    key={f.id}
                    className="group flex items-start gap-3 rounded-lg px-2 py-2 hover:bg-slate-50 dark:hover:bg-slate-800/40"
                  >
                    <button
                      onClick={() => void toggleFollowUp(f)}
                      disabled={busyFollowUp === f.id}
                      aria-label={done ? `Mark "${f.note}" as not done` : `Mark "${f.note}" as done`}
                      className="mt-0.5 text-slate-400 hover:text-emerald-600"
                    >
                      {busyFollowUp === f.id ? (
                        <Loader2 className="h-5 w-5 animate-spin" />
                      ) : done ? (
                        <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                      ) : (
                        <Circle className="h-5 w-5" />
                      )}
                    </button>
                    <div className="min-w-0 flex-1">
                      <p className={cn('text-sm text-slate-900 dark:text-slate-100', done && 'text-slate-400 line-through dark:text-slate-500')}>
                        {f.note}
                      </p>
                      {done ? (
                        <span className="text-xs text-slate-400">Done {formatDay(f.completed_at!.slice(0, 10))}</span>
                      ) : (
                        <FollowUpDate iso={f.due_on} />
                      )}
                    </div>
                    <button
                      onClick={() => void removeFollowUp(f)}
                      disabled={busyFollowUp === f.id}
                      aria-label={`Delete "${f.note}"`}
                      className="text-slate-300 opacity-0 hover:text-red-600 focus:opacity-100 group-hover:opacity-100"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        </Card>
      </div>

      <Dialog open={lostOpen} onOpenChange={setLostOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Mark as lost</DialogTitle>
            <DialogDescription>A short reason helps you spot patterns later. You can leave it blank.</DialogDescription>
          </DialogHeader>
          <Input
            value={lostReason}
            onChange={(e) => setLostReason(e.target.value)}
            placeholder="e.g. Went with another firm"
            maxLength={255}
            aria-label="Why it was lost"
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setLostOpen(false)}>Cancel</Button>
            <Button
              className="bg-slate-800 text-white hover:bg-slate-900"
              onClick={() => {
                setLostOpen(false);
                void changeStage('lost', lostReason.trim());
              }}
            >
              Mark as Lost
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this lead?</AlertDialogTitle>
            <AlertDialogDescription>
              {lead.name} and their follow-ups will be removed.
              {converted ? ' The client and matter made from this lead stay as they are.' : ''}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleting}>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={handleDelete} disabled={deleting} className="bg-red-600 text-white hover:bg-red-700">
              {deleting ? 'Deleting...' : 'Delete Lead'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {convertOpen && (
        <ConvertDialog
          lead={lead}
          members={members}
          onClose={() => setConvertOpen(false)}
          onConverted={() => {
            setConvertOpen(false);
            void load();
          }}
        />
      )}
    </div>
  );
}

function ConvertDialog({
  lead,
  members,
  onClose,
  onConverted,
}: {
  lead: BackendLeadDetail;
  members: MemberSummary[];
  onClose: () => void;
  onConverted: () => void;
}) {
  const [mode, setMode] = useState<'new' | 'existing'>('new');
  const [clientName, setClientName] = useState(lead.company || lead.name);
  const [clientType, setClientType] = useState<ClientType>(lead.company ? 'corporate' : 'individual');
  const [clientEmail, setClientEmail] = useState(lead.email ?? '');
  const [clientPhone, setClientPhone] = useState(lead.phone ?? '');
  const [clients, setClients] = useState<BackendClient[]>([]);
  const [clientSearch, setClientSearch] = useState('');
  const [existingClientId, setExistingClientId] = useState<string>('');
  const [matterTitle, setMatterTitle] = useState(`Intake: ${lead.company || lead.name}`);
  const [matterType, setMatterType] = useState<BackendMatterType>(lead.matter_type ?? 'advisory');
  const [owner, setOwner] = useState<string>(lead.assigned_to ?? NONE);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (mode !== 'existing') return;
    const timer = window.setTimeout(() => {
      listClients({ search: clientSearch || undefined, page_size: 50 })
        .then((res) => setClients(res.items))
        .catch(() => setClients([]));
    }, 250);
    return () => window.clearTimeout(timer);
  }, [mode, clientSearch]);

  const canSubmit =
    matterTitle.trim().length >= 2 &&
    (mode === 'existing' ? Boolean(existingClientId) : clientName.trim().length >= 2);

  const submit = async () => {
    if (!canSubmit) return;
    setSaving(true);
    try {
      const result = await convertLead(lead.id, {
        existing_client_id: mode === 'existing' ? existingClientId : undefined,
        client:
          mode === 'new'
            ? {
                name: clientName.trim(),
                client_type: clientType,
                email: clientEmail.trim() || undefined,
                phone: clientPhone.trim() || undefined,
              }
            : undefined,
        matter: {
          title: matterTitle.trim(),
          matter_type: matterType,
          assigned_to: owner === NONE ? undefined : owner,
        },
      });
      toast.success(`${lead.name} is now a client. Intake matter ${result.matter_reference_no} is open.`);
      onConverted();
    } catch (err) {
      handleApiError(err, 'Unable to convert this lead right now.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !saving && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Convert to client</DialogTitle>
          <DialogDescription>
            This adds the client, opens an intake matter for them, and marks the lead won.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-5">
          <div className="space-y-3">
            <div className="inline-flex rounded-lg border p-0.5" role="group" aria-label="Client">
              <Button
                type="button"
                size="sm"
                variant={mode === 'new' ? 'secondary' : 'ghost'}
                className="h-8"
                onClick={() => setMode('new')}
                aria-pressed={mode === 'new'}
              >
                New client
              </Button>
              <Button
                type="button"
                size="sm"
                variant={mode === 'existing' ? 'secondary' : 'ghost'}
                className="h-8"
                onClick={() => setMode('existing')}
                aria-pressed={mode === 'existing'}
              >
                Existing client
              </Button>
            </div>

            {mode === 'new' ? (
              <div className="space-y-3">
                <div className="space-y-1.5">
                  <Label htmlFor="convert-client-name">Client name</Label>
                  <Input id="convert-client-name" value={clientName} onChange={(e) => setClientName(e.target.value)} />
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="convert-client-type">Client type</Label>
                    <Select value={clientType} onValueChange={(v) => setClientType(v as ClientType)}>
                      <SelectTrigger id="convert-client-type"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="individual">Individual</SelectItem>
                        <SelectItem value="corporate">Company or organisation</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="convert-client-phone">Phone</Label>
                    <Input id="convert-client-phone" value={clientPhone} onChange={(e) => setClientPhone(e.target.value)} />
                  </div>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="convert-client-email">Email</Label>
                  <Input
                    id="convert-client-email"
                    type="email"
                    value={clientEmail}
                    onChange={(e) => setClientEmail(e.target.value)}
                  />
                </div>
              </div>
            ) : (
              <div className="space-y-2">
                <Input
                  value={clientSearch}
                  onChange={(e) => setClientSearch(e.target.value)}
                  placeholder="Search your clients..."
                  aria-label="Search clients"
                />
                <Select value={existingClientId} onValueChange={setExistingClientId}>
                  <SelectTrigger aria-label="Client"><SelectValue placeholder="Choose a client" /></SelectTrigger>
                  <SelectContent>
                    {clients.length === 0 && (
                      <div className="px-2 py-1.5 text-sm text-slate-400">No clients match</div>
                    )}
                    {clients.map((c) => (
                      <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
          </div>

          <div className="space-y-3 border-t border-slate-100 pt-4 dark:border-slate-800">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Intake matter</p>
            <div className="space-y-1.5">
              <Label htmlFor="convert-matter-title">Title</Label>
              <Input id="convert-matter-title" value={matterTitle} onChange={(e) => setMatterTitle(e.target.value)} />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="convert-matter-type">Area of law</Label>
                <Select value={matterType} onValueChange={(v) => setMatterType(v as BackendMatterType)}>
                  <SelectTrigger id="convert-matter-type"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {MATTER_TYPE_OPTIONS.map((o) => (
                      <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="convert-matter-owner">Lawyer</Label>
                <Select value={owner} onValueChange={setOwner}>
                  <SelectTrigger id="convert-matter-owner"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NONE}>Unassigned</SelectItem>
                    {members.map((m) => (
                      <SelectItem key={m.id} value={m.id}>{m.full_name || m.email}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button
            onClick={() => void submit()}
            disabled={!canSubmit || saving}
            className="bg-emerald-600 text-white hover:bg-emerald-700"
          >
            {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            Convert
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default LeadDetailPage;
