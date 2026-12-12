'use client';

import React from 'react';
import { Lock } from 'lucide-react';
import { cn } from '@/lib/utils';
import { navigate } from '@/lib/router';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import type { BackendMatterType } from '@/lib/api/matters';
import type { LeadSource, LeadStage } from '@/lib/api/leads';

export const SOURCE_OPTIONS: { value: LeadSource; label: string }[] = [
  { value: 'linkedin', label: 'LinkedIn' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'referral', label: 'Referral' },
  { value: 'website', label: 'Website' },
  { value: 'other', label: 'Other' },
];

export const STAGE_OPTIONS: { value: LeadStage; label: string }[] = [
  { value: 'new', label: 'New' },
  { value: 'contacted', label: 'Contacted' },
  { value: 'consultation_booked', label: 'Consultation booked' },
  { value: 'proposal_sent', label: 'Proposal sent' },
  { value: 'won', label: 'Won' },
  { value: 'lost', label: 'Lost' },
];

/** The stages a lead can be moved to by hand. Won comes only from converting. */
export const OPEN_STAGES: LeadStage[] = ['new', 'contacted', 'consultation_booked', 'proposal_sent'];

const MATTER_TYPES: BackendMatterType[] = [
  'advisory',
  'litigation',
  'compliance',
  'drafting',
  'transactional',
  'corporate',
  'property',
  'intellectual_property',
  'labour',
  'adr',
  'probate',
  'entertainment',
  'sports',
  'audit',
];

export function matterTypeLabel(type: BackendMatterType): string {
  if (type === 'adr') return 'ADR';
  return type.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

export const MATTER_TYPE_OPTIONS = MATTER_TYPES.map((value) => ({ value, label: matterTypeLabel(value) }));

export function sourceLabel(source: LeadSource): string {
  return SOURCE_OPTIONS.find((o) => o.value === source)?.label ?? source;
}

export function stageLabel(stage: LeadStage): string {
  return STAGE_OPTIONS.find((o) => o.value === stage)?.label ?? stage;
}

const STAGE_CLASS: Record<LeadStage, string> = {
  new: 'badge-intake',
  contacted: 'badge-in_review',
  consultation_booked: 'badge-pending',
  proposal_sent: 'badge-pending',
  won: 'badge-open',
  lost: 'badge-archived',
};

export function StageBadge({ stage, className }: { stage: LeadStage; className?: string }) {
  return (
    <Badge variant="outline" className={cn('border text-xs', STAGE_CLASS[stage], className)}>
      {stageLabel(stage)}
    </Badge>
  );
}

export function SourceBadge({ source, referredBy }: { source: LeadSource; referredBy?: string | null }) {
  return (
    <Badge variant="outline" className="border border-slate-200 bg-slate-50 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-800/40 dark:text-slate-300">
      {sourceLabel(source)}
      {source === 'referral' && referredBy ? `: ${referredBy}` : ''}
    </Badge>
  );
}

/** Today as YYYY-MM-DD in the browser's own time zone. */
export function todayIso(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

/** A YYYY-MM-DD date shown as "12 Dec 2026", without a time-zone shift. */
export function formatDay(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-NG', { day: 'numeric', month: 'short', year: 'numeric' });
}

export function FollowUpDate({ iso }: { iso: string | null }) {
  if (!iso) return <span className="text-sm text-slate-400">None set</span>;
  const today = todayIso();
  const overdue = iso < today;
  const isToday = iso === today;
  return (
    <span
      className={cn(
        'text-sm',
        overdue && 'font-medium text-red-600 dark:text-red-400',
        isToday && 'font-medium text-amber-600 dark:text-amber-400',
        !overdue && !isToday && 'text-slate-600 dark:text-slate-400'
      )}
    >
      {formatDay(iso)}
      {overdue ? ' (overdue)' : isToday ? ' (today)' : ''}
    </span>
  );
}

export function LeadsGate() {
  return (
    <div className="flex flex-col items-center justify-center py-20 text-center">
      <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-slate-100 dark:bg-slate-800">
        <Lock className="h-8 w-8 text-slate-400" />
      </div>
      <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-50">Leads come with Professional and up</h2>
      <p className="mt-1 max-w-sm text-sm text-slate-500 dark:text-slate-400">
        Track prospects from LinkedIn, WhatsApp, referrals and your website, keep their follow-ups in one place,
        and turn them into clients in one step.
      </p>
      <Button className="mt-6 bg-emerald-600 text-white hover:bg-emerald-700" onClick={() => navigate('/admin/billing')}>
        View Plans
      </Button>
    </div>
  );
}
