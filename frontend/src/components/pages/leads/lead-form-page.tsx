'use client';

import React, { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Loader2, Save, X } from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { navigate, useCurrentRoute, useRouteParams } from '@/lib/router';
import { handleApiError, extractErrorMessage } from '@/lib/error-utils';
import { useSubscription } from '@/hooks/use-subscription';
import { listMembers, type MemberSummary } from '@/lib/api/members';
import type { BackendMatterType } from '@/lib/api/matters';
import {
  createLead,
  getLead,
  updateLead,
  type BackendLead,
  type LeadSource,
  type LeadStage,
  type LeadUpsertPayload,
} from '@/lib/api/leads';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { LeadsGate, MATTER_TYPE_OPTIONS, OPEN_STAGES, SOURCE_OPTIONS, stageLabel } from './lead-shared';

const NONE = '__none__';

interface LeadFormData {
  name: string;
  company: string;
  email: string;
  phone: string;
  source: LeadSource;
  referred_by: string;
  source_detail: string;
  stage: LeadStage;
  lost_reason: string;
  matter_type: BackendMatterType | typeof NONE;
  assigned_to: string;
  notes: string;
  next_follow_up_on: string;
  follow_up_note: string;
}

interface FormErrors {
  name?: string;
  email?: string;
  referred_by?: string;
}

const SOURCE_DETAIL_HINT: Record<LeadSource, string> = {
  linkedin: 'Profile link or the post they came from',
  whatsapp: 'Number or group they came through',
  referral: 'Anything else about the referral',
  website: 'Page or form they used',
  other: 'Where they came from',
};

function toFormData(lead?: BackendLead | null): LeadFormData {
  return {
    name: lead?.name ?? '',
    company: lead?.company ?? '',
    email: lead?.email ?? '',
    phone: lead?.phone ?? '',
    source: lead?.source ?? 'linkedin',
    referred_by: lead?.referred_by ?? '',
    source_detail: lead?.source_detail ?? '',
    stage: lead?.stage ?? 'new',
    lost_reason: lead?.lost_reason ?? '',
    matter_type: lead?.matter_type ?? NONE,
    assigned_to: lead?.assigned_to ?? NONE,
    notes: lead?.notes ?? '',
    next_follow_up_on: '',
    follow_up_note: '',
  };
}

function validate(data: LeadFormData): FormErrors {
  const errors: FormErrors = {};
  if (data.name.trim().length < 2) errors.name = 'Name needs at least 2 characters';
  if (data.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(data.email.trim())) {
    errors.email = 'Please enter a valid email address';
  }
  if (data.source === 'referral' && !data.referred_by.trim()) {
    errors.referred_by = 'Say who referred them';
  }
  return errors;
}

export function LeadFormPage() {
  const { canUseLeads, isLoading: subLoading } = useSubscription();
  const route = useCurrentRoute();
  const params = useRouteParams();
  const isEditMode = route.includes('/edit');
  const leadId = params.id;

  const [existing, setExisting] = useState<BackendLead | null>(null);
  const [members, setMembers] = useState<MemberSummary[]>([]);
  const [formData, setFormData] = useState<LeadFormData>(() => toFormData());
  const [errors, setErrors] = useState<FormErrors>({});
  const [isBootstrapping, setIsBootstrapping] = useState(isEditMode);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const submittingRef = useRef(false);
  const idempotencyKeyRef = useRef<string>(crypto.randomUUID());

  useEffect(() => {
    if (!canUseLeads) return;
    listMembers()
      .then((list) => setMembers(list.filter((m) => m.is_active && m.role !== 'viewer')))
      .catch(() => setMembers([]));
  }, [canUseLeads]);

  useEffect(() => {
    if (!canUseLeads || !isEditMode || !leadId) {
      setIsBootstrapping(false);
      return;
    }
    let cancelled = false;
    setIsBootstrapping(true);
    setLoadError(null);
    getLead(leadId)
      .then((lead) => {
        if (cancelled) return;
        setExisting(lead);
        setFormData(toFormData(lead));
      })
      .catch((err) => {
        if (!cancelled) setLoadError(extractErrorMessage(err, 'Unable to load this lead.'));
      })
      .finally(() => {
        if (!cancelled) setIsBootstrapping(false);
      });
    return () => {
      cancelled = true;
    };
  }, [canUseLeads, isEditMode, leadId]);

  const update = <K extends keyof LeadFormData>(field: K, value: LeadFormData[K]) => {
    setFormData((current) => ({ ...current, [field]: value }));
    if (errors[field as keyof FormErrors]) setErrors((current) => ({ ...current, [field]: undefined }));
  };

  const handleCancel = () => navigate(isEditMode && leadId ? `/leads/${leadId}` : '/leads');

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (submittingRef.current) return;
    const found = validate(formData);
    if (Object.keys(found).length > 0) {
      setErrors(found);
      return;
    }

    const payload: LeadUpsertPayload = {
      name: formData.name.trim(),
      company: formData.company.trim() || null,
      email: formData.email.trim() || null,
      phone: formData.phone.trim() || null,
      source: formData.source,
      referred_by: formData.source === 'referral' ? formData.referred_by.trim() || null : null,
      source_detail: formData.source_detail.trim() || null,
      matter_type: formData.matter_type === NONE ? null : formData.matter_type,
      assigned_to: formData.assigned_to === NONE ? null : formData.assigned_to,
      notes: formData.notes.trim() || null,
    };
    const converted = Boolean(existing?.converted_at);
    if (!converted) {
      payload.stage = formData.stage;
      payload.lost_reason = formData.stage === 'lost' ? formData.lost_reason.trim() || null : null;
    }

    submittingRef.current = true;
    setIsSaving(true);
    try {
      if (isEditMode && leadId) {
        const saved = await updateLead(leadId, payload);
        toast.success(`${saved.name} has been updated.`);
        navigate(`/leads/${saved.id}`);
      } else {
        const saved = await createLead({
          ...payload,
          next_follow_up_on: formData.next_follow_up_on || null,
          follow_up_note: formData.follow_up_note.trim() || null,
          idempotency_key: idempotencyKeyRef.current,
        });
        toast.success(`${saved.name} has been added to your leads.`);
        navigate(`/leads/${saved.id}`);
      }
    } catch (err) {
      handleApiError(err, 'Unable to save this lead right now.');
    } finally {
      submittingRef.current = false;
      setIsSaving(false);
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

  const title = isEditMode ? 'Edit Lead' : 'New Lead';
  const header = (
    <div className="flex items-center gap-4">
      <Button
        variant="ghost"
        size="icon"
        aria-label="Go back"
        onClick={handleCancel}
        className="h-9 w-9 text-slate-500 hover:text-slate-700"
      >
        <ArrowLeft className="h-5 w-5" />
      </Button>
      <div>
        <h1 className="page-title">{title}</h1>
        <p className="page-description">
          {isEditMode ? (existing ? `Update details for ${existing.name}` : 'Update lead details') : 'Add a prospect you want to win'}
        </p>
      </div>
    </div>
  );

  if (isBootstrapping || loadError) {
    return (
      <div className="mx-auto max-w-2xl space-y-6">
        {header}
        <Card className="shadow-sm">
          <CardContent className="flex items-center gap-3 py-10">
            {loadError ? (
              <div className="space-y-4">
                <p className="text-sm text-slate-600 dark:text-slate-400">{loadError}</p>
                <Button variant="outline" onClick={() => navigate('/leads')}>Back to Leads</Button>
              </div>
            ) : (
              <>
                <Loader2 className="h-5 w-5 animate-spin text-emerald-600" />
                <span className="text-sm text-slate-600 dark:text-slate-400">Fetching the latest lead record.</span>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    );
  }

  const converted = Boolean(existing?.converted_at);

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      {header}
      <Card className="shadow-sm">
        <CardHeader className="pb-0">
          <CardTitle className="text-base font-semibold">Lead Details</CardTitle>
        </CardHeader>
        <CardContent className="pt-6">
          <form onSubmit={handleSubmit} className="space-y-5">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="lead-name">
                  Name <span className="text-red-500">*</span>
                </Label>
                <Input
                  id="lead-name"
                  placeholder="e.g. Ngozi Okafor"
                  value={formData.name}
                  onChange={(e) => update('name', e.target.value)}
                  className={cn('h-10', errors.name && 'border-red-300 focus-visible:ring-red-300')}
                />
                {errors.name && <p className="text-sm text-red-500">{errors.name}</p>}
              </div>
              <div className="space-y-2">
                <Label htmlFor="lead-company">Company</Label>
                <Input
                  id="lead-company"
                  placeholder="e.g. Kestrel Capital Plc"
                  value={formData.company}
                  onChange={(e) => update('company', e.target.value)}
                  className="h-10"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="lead-email">Email Address</Label>
                <Input
                  id="lead-email"
                  type="email"
                  value={formData.email}
                  onChange={(e) => update('email', e.target.value)}
                  className={cn('h-10', errors.email && 'border-red-300 focus-visible:ring-red-300')}
                />
                {errors.email && <p className="text-sm text-red-500">{errors.email}</p>}
              </div>
              <div className="space-y-2">
                <Label htmlFor="lead-phone">Phone or WhatsApp</Label>
                <Input
                  id="lead-phone"
                  type="tel"
                  placeholder="+234 803 000 0000"
                  value={formData.phone}
                  onChange={(e) => update('phone', e.target.value)}
                  className="h-10"
                />
              </div>
            </div>

            <div className="space-y-4 border-t border-slate-100 pt-4 dark:border-slate-800">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Where they came from</p>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="lead-source">Source</Label>
                  <Select value={formData.source} onValueChange={(v) => update('source', v as LeadSource)}>
                    <SelectTrigger id="lead-source" className="h-10"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {SOURCE_OPTIONS.map((o) => (
                        <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                {formData.source === 'referral' && (
                  <div className="space-y-2">
                    <Label htmlFor="lead-referred-by">
                      Referred by <span className="text-red-500">*</span>
                    </Label>
                    <Input
                      id="lead-referred-by"
                      placeholder="Who sent them to you"
                      value={formData.referred_by}
                      onChange={(e) => update('referred_by', e.target.value)}
                      className={cn('h-10', errors.referred_by && 'border-red-300 focus-visible:ring-red-300')}
                    />
                    {errors.referred_by && <p className="text-sm text-red-500">{errors.referred_by}</p>}
                  </div>
                )}
              </div>
              <div className="space-y-2">
                <Label htmlFor="lead-source-detail">Source details</Label>
                <Input
                  id="lead-source-detail"
                  placeholder={SOURCE_DETAIL_HINT[formData.source]}
                  value={formData.source_detail}
                  onChange={(e) => update('source_detail', e.target.value)}
                  className="h-10"
                />
              </div>
            </div>

            <div className="space-y-4 border-t border-slate-100 pt-4 dark:border-slate-800">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">The work</p>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="lead-stage">Stage</Label>
                  {converted ? (
                    <p className="pt-2 text-sm text-slate-600 dark:text-slate-400">
                      Won. This lead is now a client, so its stage is fixed.
                    </p>
                  ) : (
                    <Select value={formData.stage} onValueChange={(v) => update('stage', v as LeadStage)}>
                      <SelectTrigger id="lead-stage" className="h-10"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        {[...OPEN_STAGES, 'lost' as LeadStage].map((s) => (
                          <SelectItem key={s} value={s}>{stageLabel(s)}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  )}
                </div>
                <div className="space-y-2">
                  <Label htmlFor="lead-area">Area of law</Label>
                  <Select
                    value={formData.matter_type}
                    onValueChange={(v) => update('matter_type', v as LeadFormData['matter_type'])}
                  >
                    <SelectTrigger id="lead-area" className="h-10"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value={NONE}>Not sure yet</SelectItem>
                      {MATTER_TYPE_OPTIONS.map((o) => (
                        <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>
              {!converted && formData.stage === 'lost' && (
                <div className="space-y-2">
                  <Label htmlFor="lead-lost-reason">Why it was lost</Label>
                  <Input
                    id="lead-lost-reason"
                    placeholder="e.g. Went with another firm"
                    value={formData.lost_reason}
                    onChange={(e) => update('lost_reason', e.target.value)}
                    className="h-10"
                  />
                </div>
              )}
              <div className="space-y-2">
                <Label htmlFor="lead-owner">Owner</Label>
                <Select value={formData.assigned_to} onValueChange={(v) => update('assigned_to', v)}>
                  <SelectTrigger id="lead-owner" className="h-10"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NONE}>Unassigned</SelectItem>
                    {members.map((m) => (
                      <SelectItem key={m.id} value={m.id}>{m.full_name || m.email}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <Label htmlFor="lead-notes">Notes</Label>
                <Textarea
                  id="lead-notes"
                  placeholder="What they need, what was said, anything to remember..."
                  value={formData.notes}
                  onChange={(e) => update('notes', e.target.value)}
                  className="min-h-[100px] resize-y"
                />
              </div>
            </div>

            {!isEditMode && (
              <div className="space-y-4 border-t border-slate-100 pt-4 dark:border-slate-800">
                <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">First follow-up</p>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-[180px_1fr]">
                  <div className="space-y-2">
                    <Label htmlFor="lead-follow-up-on">Date</Label>
                    <Input
                      id="lead-follow-up-on"
                      type="date"
                      value={formData.next_follow_up_on}
                      onChange={(e) => update('next_follow_up_on', e.target.value)}
                      className="h-10"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="lead-follow-up-note">What to do</Label>
                    <Input
                      id="lead-follow-up-note"
                      placeholder="e.g. Send the engagement proposal"
                      value={formData.follow_up_note}
                      onChange={(e) => update('follow_up_note', e.target.value)}
                      className="h-10"
                      disabled={!formData.next_follow_up_on}
                    />
                  </div>
                </div>
              </div>
            )}

            <div className="flex items-center justify-end gap-3 border-t border-slate-100 pt-4 dark:border-slate-800">
              <Button type="button" variant="outline" onClick={handleCancel} disabled={isSaving}>
                <X className="mr-2 h-4 w-4" />
                Cancel
              </Button>
              <Button type="submit" disabled={isSaving} className="bg-emerald-600 text-white hover:bg-emerald-700">
                {isSaving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Save className="mr-2 h-4 w-4" />}
                {isEditMode ? 'Save Changes' : 'Add Lead'}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}

export default LeadFormPage;
