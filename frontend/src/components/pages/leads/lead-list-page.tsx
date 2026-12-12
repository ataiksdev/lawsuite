'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertCircle, CalendarClock, Columns3, List, Loader2, Plus, Search, Target } from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { navigate } from '@/lib/router';
import { ApiClientError } from '@/lib/api-client';
import { useSubscription } from '@/hooks/use-subscription';
import {
  getLeadSummary,
  listLeads,
  updateLead,
  type BackendLead,
  type LeadSource,
  type LeadStage,
  type LeadSummary,
} from '@/lib/api/leads';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Card, CardContent } from '@/components/ui/card';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  FollowUpDate,
  LeadsGate,
  OPEN_STAGES,
  SOURCE_OPTIONS,
  SourceBadge,
  StageBadge,
  stageLabel,
} from './lead-shared';

type View = 'list' | 'pipeline';
type Scope = 'open' | 'won' | 'lost';
type DueFilter = 'all' | 'overdue' | 'today' | 'week';

function errorMessage(err: unknown, fallback: string) {
  return err instanceof ApiClientError ? err.detail : fallback;
}

export function LeadListPage() {
  const { canUseLeads, isLoading: subLoading } = useSubscription();
  const [view, setView] = useState<View>('list');
  const [scope, setScope] = useState<Scope>('open');
  const [search, setSearch] = useState('');
  const [source, setSource] = useState<LeadSource | 'all'>('all');
  const [due, setDue] = useState<DueFilter>('all');
  const [leads, setLeads] = useState<BackendLead[]>([]);
  const [summary, setSummary] = useState<LeadSummary | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [movingId, setMovingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const [list, counts] = await Promise.all([
        listLeads({
          stage: scope === 'open' ? undefined : scope,
          source: source === 'all' ? undefined : source,
          due: due === 'all' ? undefined : due,
          page_size: 200,
        }),
        getLeadSummary(),
      ]);
      setLeads(list.items);
      setSummary(counts);
    } catch (err) {
      setError(errorMessage(err, 'Unable to load leads right now.'));
    } finally {
      setIsLoading(false);
    }
  }, [scope, source, due]);

  useEffect(() => {
    if (!subLoading && canUseLeads) void load();
  }, [subLoading, canUseLeads, load]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return leads;
    return leads.filter((lead) =>
      [lead.name, lead.company, lead.email, lead.phone, lead.referred_by]
        .filter(Boolean)
        .some((value) => (value as string).toLowerCase().includes(q))
    );
  }, [leads, search]);

  const moveStage = async (lead: BackendLead, stage: LeadStage) => {
    if (stage === lead.stage) return;
    setMovingId(lead.id);
    try {
      const updated = await updateLead(lead.id, { stage });
      setLeads((current) =>
        scope === 'open' && !OPEN_STAGES.includes(stage)
          ? current.filter((l) => l.id !== lead.id)
          : current.map((l) => (l.id === lead.id ? updated : l))
      );
      setSummary((s) =>
        s ? { ...s, by_stage: { ...s.by_stage, [lead.stage]: s.by_stage[lead.stage] - 1, [stage]: s.by_stage[stage] + 1 } } : s
      );
      toast.success(`${lead.name} moved to ${stageLabel(stage)}.`);
    } catch (err) {
      toast.error(errorMessage(err, 'Unable to move the lead.'));
    } finally {
      setMovingId(null);
    }
  };

  if (subLoading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="h-6 w-6 animate-spin text-emerald-600" />
      </div>
    );
  }
  if (!canUseLeads) return <LeadsGate />;

  const openCount = summary ? OPEN_STAGES.reduce((sum, s) => sum + summary.by_stage[s], 0) : 0;
  const scopeChips: { value: Scope; label: string; count: number }[] = [
    { value: 'open', label: 'Open', count: openCount },
    { value: 'won', label: 'Won', count: summary?.by_stage.won ?? 0 },
    { value: 'lost', label: 'Lost', count: summary?.by_stage.lost ?? 0 },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="page-title">Leads</h1>
          <p className="page-description">Prospects you are still winning, from every channel.</p>
        </div>
        <Button
          onClick={() => navigate('/leads/new')}
          className="bg-emerald-600 text-white shadow-sm hover:bg-emerald-700"
        >
          <Plus className="mr-2 h-4 w-4" />
          Add Lead
        </Button>
      </div>

      {summary && (summary.overdue_follow_ups > 0 || summary.due_today_follow_ups > 0) && (
        <div className="flex flex-wrap gap-2">
          {summary.overdue_follow_ups > 0 && (
            <button
              onClick={() => { setScope('open'); setDue('overdue'); }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-100 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
            >
              <AlertCircle className="h-4 w-4" />
              {summary.overdue_follow_ups} overdue follow-up{summary.overdue_follow_ups === 1 ? '' : 's'}
            </button>
          )}
          {summary.due_today_follow_ups > 0 && (
            <button
              onClick={() => { setScope('open'); setDue('today'); }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-sm font-medium text-amber-700 hover:bg-amber-100 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300"
            >
              <CalendarClock className="h-4 w-4" />
              {summary.due_today_follow_ups} due today
            </button>
          )}
        </div>
      )}

      <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
        <div className="relative max-w-md flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <Input
            placeholder="Search by name, company, email, phone or referrer..."
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            className="h-9 pl-9"
            aria-label="Search leads"
          />
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {scopeChips.map((chip) => (
            <button
              key={chip.value}
              onClick={() => setScope(chip.value)}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-medium transition-colors',
                scope === chip.value
                  ? 'bg-emerald-600 text-white shadow-sm'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'
              )}
            >
              {chip.label}
              <span
                className={cn(
                  'rounded-full px-1.5 py-0.5 text-xs',
                  scope === chip.value ? 'bg-emerald-500 text-white' : 'bg-slate-200 text-slate-500 dark:bg-slate-700 dark:text-slate-400'
                )}
              >
                {chip.count}
              </span>
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select value={source} onValueChange={(v) => setSource(v as LeadSource | 'all')}>
            <SelectTrigger className="h-9 w-[150px]" aria-label="Filter by source">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All sources</SelectItem>
              {SOURCE_OPTIONS.map((o) => (
                <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={due} onValueChange={(v) => setDue(v as DueFilter)}>
            <SelectTrigger className="h-9 w-[170px]" aria-label="Filter by follow-up">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any follow-up date</SelectItem>
              <SelectItem value="overdue">Overdue</SelectItem>
              <SelectItem value="today">Due today</SelectItem>
              <SelectItem value="week">Due within a week</SelectItem>
            </SelectContent>
          </Select>
          <div className="inline-flex rounded-lg border p-0.5" role="group" aria-label="View">
            <Button
              variant={view === 'list' ? 'secondary' : 'ghost'}
              size="sm"
              className="h-8"
              onClick={() => setView('list')}
              aria-pressed={view === 'list'}
            >
              <List className="mr-1.5 h-4 w-4" /> List
            </Button>
            <Button
              variant={view === 'pipeline' ? 'secondary' : 'ghost'}
              size="sm"
              className="h-8"
              onClick={() => { setView('pipeline'); setScope('open'); }}
              aria-pressed={view === 'pipeline'}
            >
              <Columns3 className="mr-1.5 h-4 w-4" /> Pipeline
            </Button>
          </div>
        </div>
      </div>

      {isLoading ? (
        <div className="flex items-center justify-center py-16">
          <Loader2 className="h-8 w-8 animate-spin text-emerald-600" />
        </div>
      ) : error ? (
        <Card className="border-dashed">
          <CardContent className="flex flex-col items-center gap-3 py-16 text-center">
            <Target className="h-12 w-12 text-slate-300" />
            <p className="font-medium text-slate-900 dark:text-slate-100">Could not load leads</p>
            <p className="text-sm text-slate-500 dark:text-slate-400">{error}</p>
            <Button variant="outline" onClick={() => void load()}>Try Again</Button>
          </CardContent>
        </Card>
      ) : view === 'pipeline' ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
          {OPEN_STAGES.map((stage) => {
            const column = visible.filter((lead) => lead.stage === stage);
            return (
              <div key={stage} className="rounded-xl border bg-slate-50/60 p-3 dark:bg-slate-900/30">
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-200">{stageLabel(stage)}</h2>
                  <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs text-slate-600 dark:bg-slate-700 dark:text-slate-300">
                    {column.length}
                  </span>
                </div>
                <div className="space-y-2">
                  {column.length === 0 && <p className="py-6 text-center text-xs text-slate-400">No leads here</p>}
                  {column.map((lead) => (
                    <Card key={lead.id} className="card-legal cursor-pointer" onClick={() => navigate(`/leads/${lead.id}`)}>
                      <CardContent className="space-y-2 p-3">
                        <div>
                          <p className="truncate font-medium text-slate-900 dark:text-slate-100">{lead.name}</p>
                          {lead.company && <p className="truncate text-xs text-slate-500">{lead.company}</p>}
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <SourceBadge source={lead.source} referredBy={lead.referred_by} />
                        </div>
                        <div className="text-xs">
                          <span className="text-slate-500">Next: </span>
                          <FollowUpDate iso={lead.next_follow_up_on} />
                        </div>
                        <div onClick={(event) => event.stopPropagation()}>
                          <Select
                            value={lead.stage}
                            onValueChange={(v) => void moveStage(lead, v as LeadStage)}
                            disabled={movingId === lead.id}
                          >
                            <SelectTrigger className="h-7 text-xs" aria-label={`Move ${lead.name} to another stage`}>
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {[...OPEN_STAGES, 'lost' as LeadStage].map((s) => (
                                <SelectItem key={s} value={s}>{stageLabel(s)}</SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                      </CardContent>
                    </Card>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      ) : visible.length === 0 ? (
        <Card className="border-dashed">
          <CardContent className="flex flex-col items-center gap-3 py-16 text-center text-slate-400">
            <Target className="h-12 w-12 stroke-1" />
            <p className="text-lg font-medium">No leads found</p>
            <p className="text-sm">
              {search || source !== 'all' || due !== 'all'
                ? 'Try another search or filter.'
                : 'Add a prospect from LinkedIn, WhatsApp, a referral or your website.'}
            </p>
          </CardContent>
        </Card>
      ) : (
        <>
          <div className="hidden overflow-hidden rounded-xl border bg-card shadow-sm md:block">
            <Table>
              <TableHeader>
                <TableRow className="bg-slate-50 dark:bg-slate-900/30">
                  <TableHead className="w-[260px]">Lead</TableHead>
                  <TableHead>Source</TableHead>
                  <TableHead>Stage</TableHead>
                  <TableHead>Next follow-up</TableHead>
                  <TableHead className="hidden lg:table-cell">Owner</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {visible.map((lead) => (
                  <TableRow key={lead.id} className="table-row-legal cursor-pointer" onClick={() => navigate(`/leads/${lead.id}`)}>
                    <TableCell>
                      <p className="truncate font-medium text-slate-900 dark:text-slate-100">{lead.name}</p>
                      <p className="truncate text-xs text-slate-500">
                        {[lead.company, lead.phone || lead.email].filter(Boolean).join(' · ') || '—'}
                      </p>
                    </TableCell>
                    <TableCell><SourceBadge source={lead.source} referredBy={lead.referred_by} /></TableCell>
                    <TableCell><StageBadge stage={lead.stage} /></TableCell>
                    <TableCell><FollowUpDate iso={lead.next_follow_up_on} /></TableCell>
                    <TableCell className="hidden lg:table-cell">
                      <span className="text-sm text-slate-600 dark:text-slate-400">{lead.assignee_name || '—'}</span>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <div className="space-y-3 md:hidden">
            {visible.map((lead) => (
              <Card key={lead.id} className="card-legal cursor-pointer" onClick={() => navigate(`/leads/${lead.id}`)}>
                <CardContent className="space-y-2 p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate font-medium text-slate-900 dark:text-slate-100">{lead.name}</p>
                      {lead.company && <p className="truncate text-sm text-slate-500">{lead.company}</p>}
                    </div>
                    <StageBadge stage={lead.stage} />
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <SourceBadge source={lead.source} referredBy={lead.referred_by} />
                    <FollowUpDate iso={lead.next_follow_up_on} />
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

export default LeadListPage;
