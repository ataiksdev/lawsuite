'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Loader2, Save, X, CalendarIcon, Plus, Gavel } from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { navigate, useCurrentRoute, useRouteParams } from '@/lib/router';
import { ApiClientError } from '@/lib/api-client';
import { handleApiError, extractErrorMessage } from '@/lib/error-utils';
import { createClient, listClients, type BackendClient } from '@/lib/api/clients';
import { listMembers, type MemberSummary } from '@/lib/api/members';
import {
  createMatter,
  getMatter,
  updateMatter,
  type BackendMatter,
  type MatterUpsertPayload,
} from '@/lib/api/matters';
import { MatterType } from '@/lib/types';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Calendar } from '@/components/ui/calendar';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';

interface FormErrors {
  title?: string;
  client_id?: string;
  matter_type?: string;
  reference_no?: string;
}

interface MatterFormData {
  title: string;
  clientId: string;
  matterType: string;
  description: string;
  assignedTo: string;
  targetCloseDate?: Date;
  referenceNo: string;
  suitNo: string;
  court: string;
  courtDivision: string;
  judge: string;
  opposingParty: string;
  opposingCounsel: string;
}

const COURT_FIELDS: Array<{
  key: 'suitNo' | 'court' | 'courtDivision' | 'judge' | 'opposingParty' | 'opposingCounsel';
  label: string;
  placeholder: string;
}> = [
  { key: 'suitNo', label: 'Suit No.', placeholder: 'e.g. FHC/ABJ/CS/1234/2026' },
  { key: 'court', label: 'Court', placeholder: 'e.g. Federal High Court' },
  { key: 'courtDivision', label: 'Division', placeholder: 'e.g. Abuja Judicial Division' },
  { key: 'judge', label: 'Judge', placeholder: 'e.g. Hon. Justice A.B. Okafor' },
  { key: 'opposingParty', label: 'Opposing party', placeholder: 'e.g. Harbourline Finance Ltd' },
  { key: 'opposingCounsel', label: 'Opposing counsel', placeholder: 'e.g. C.D. Eze, Esq.' },
];

// Matter types where a court or tribunal is usually involved.
const COURT_MATTER_TYPES = new Set(['litigation', 'labour', 'adr', 'probate']);

function validateForm(data: MatterFormData): FormErrors {
  const errors: FormErrors = {};
  if (!data.title.trim()) {
    errors.title = 'Matter title is required';
  }
  if (!data.clientId) {
    errors.client_id = 'Please select a client';
  }
  if (!data.matterType) {
    errors.matter_type = 'Please select a matter type';
  }
  if (data.referenceNo.length > 50) {
    errors.reference_no = 'Keep the reference to 50 characters or fewer';
  }
  return errors;
}

function toDate(value?: string | null): Date | undefined {
  return value ? new Date(value) : undefined;
}

function mapMatterToFormData(matter?: BackendMatter | null): MatterFormData {
  return {
    title: matter?.title ?? '',
    clientId: matter?.client_id ?? '',
    matterType: matter?.matter_type ?? '',
    description: matter?.description ?? '',
    assignedTo: matter?.assigned_to ?? 'none',
    targetCloseDate: toDate(matter?.target_close_at),
    referenceNo: matter?.reference_no ?? '',
    suitNo: matter?.suit_no ?? '',
    court: matter?.court ?? '',
    courtDivision: matter?.court_division ?? '',
    judge: matter?.judge ?? '',
    opposingParty: matter?.opposing_party ?? '',
    opposingCounsel: matter?.opposing_counsel ?? '',
  };
}

function hasCourtDetails(data: MatterFormData) {
  return COURT_FIELDS.some(({ key }) => data[key].trim() !== '');
}

const MATTER_TYPE_OPTIONS = [
  { value: MatterType.ADVISORY, label: 'Advisory' },
  { value: MatterType.LITIGATION, label: 'Litigation' },
  { value: MatterType.COMPLIANCE, label: 'Compliance' },
  { value: MatterType.DRAFTING, label: 'Drafting' },
  { value: MatterType.TRANSACTIONAL, label: 'Transactional' },
  { value: MatterType.CORPORATE, label: 'Corporate' },
  { value: MatterType.PROPERTY, label: 'Property' },
  { value: MatterType.INTELLECTUAL_PROPERTY, label: 'Intellectual Property' },
  { value: MatterType.LABOUR, label: 'Labour' },
  { value: MatterType.ADR, label: 'ADR' },
  { value: MatterType.PROBATE, label: 'Probate' },
  { value: MatterType.ENTERTAINMENT, label: 'Entertainment' },
  { value: MatterType.SPORTS, label: 'Sports' },
  { value: MatterType.AUDIT, label: 'Audit' },
];

export function MatterFormPage() {
  const route = useCurrentRoute();
  const params = useRouteParams();
  const isEditMode = route.includes('/edit');
  const matterId = params.id;

  const [formData, setFormData] = useState<MatterFormData>(() => {
    const initial = mapMatterToFormData();
    // "Open a matter for this client" on a client page hands the client over here.
    try {
      const clientId = sessionStorage.getItem('lawmate.newMatterClientId');
      // Removed once the form has loaded, not here: React may run this
      // initialiser twice in development.
      if (clientId) {
        return { ...initial, clientId };
      }
    } catch {
      // ignore
    }
    return initial;
  });
  const [clients, setClients] = useState<BackendClient[]>([]);
  const [members, setMembers] = useState<MemberSummary[]>([]);
  const [existingMatter, setExistingMatter] = useState<BackendMatter | null>(null);
  const [isBootstrapping, setIsBootstrapping] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [errors, setErrors] = useState<FormErrors>({});
  const [showCourtFields, setShowCourtFields] = useState(false);
  const [quickClientOpen, setQuickClientOpen] = useState(false);
  const [quickClientName, setQuickClientName] = useState('');
  const [quickClientPhone, setQuickClientPhone] = useState('');
  const [quickClientSaving, setQuickClientSaving] = useState(false);
  const quickClientKeyRef = useRef<string>(crypto.randomUUID());
  // Guards against a second submission landing before React re-renders the
  // disabled button (fast double-click, or a retry after a network error
  // made the first request look like it failed).
  const submittingRef = useRef(false);
  // Stable for the lifetime of this create form — a retry reuses the same
  // key so the backend returns the original row instead of a duplicate.
  const idempotencyKeyRef = useRef<string>(crypto.randomUUID());

  useEffect(() => {
    let cancelled = false;

    async function loadFormData() {
      setIsBootstrapping(true);
      setLoadError(null);

      try {
        const [clientResponse, memberResponse, matterResponse] = await Promise.all([
          listClients({ include_inactive: false, page_size: 100 }),
          listMembers(),
          isEditMode && matterId ? getMatter(matterId) : Promise.resolve(null),
        ]);

        if (!cancelled) {
          setClients(clientResponse.items.filter((client) => client.is_active));
          setMembers(memberResponse.filter((member) => member.is_active));
          setExistingMatter(matterResponse);
          // On a new matter, keep a client handed over from a client page.
          try {
            sessionStorage.removeItem('lawmate.newMatterClientId');
          } catch {
            // ignore
          }
          setFormData((current) =>
            matterResponse
              ? mapMatterToFormData(matterResponse)
              : { ...mapMatterToFormData(null), clientId: current.clientId }
          );
        }
      } catch (err) {
        if (!cancelled) {
          setLoadError(extractErrorMessage(err, 'Unable to load the matter form right now.'));
        }
      } finally {
        if (!cancelled) {
          setIsBootstrapping(false);
        }
      }
    }

    loadFormData();

    return () => {
      cancelled = true;
    };
  }, [isEditMode, matterId]);

  const pageTitle = isEditMode ? 'Edit Matter' : 'New Matter';
  const pageDescription = useMemo(() => {
    if (isEditMode) {
      return existingMatter
        ? `Update matter: ${existingMatter.reference_no}`
        : 'Update matter details';
    }
    return 'Create a new legal matter or engagement';
  }, [existingMatter, isEditMode]);

  const courtFieldsVisible =
    showCourtFields || COURT_MATTER_TYPES.has(formData.matterType) || hasCourtDetails(formData);

  const handleQuickClient = async () => {
    const name = quickClientName.trim();
    if (name.length < 2 || quickClientSaving) return;
    setQuickClientSaving(true);
    try {
      const created = await createClient({
        name,
        phone: quickClientPhone.trim() || undefined,
        idempotency_key: quickClientKeyRef.current,
      });
      setClients((current) => [...current, created].sort((a, b) => a.name.localeCompare(b.name)));
      updateField('clientId', created.id);
      setQuickClientOpen(false);
      setQuickClientName('');
      setQuickClientPhone('');
      quickClientKeyRef.current = crypto.randomUUID();
      toast.success(`Client "${created.name}" added. You can fill in the rest on the client's page later.`);
    } catch (err) {
      handleApiError(err, 'Unable to add the client right now.');
    } finally {
      setQuickClientSaving(false);
    }
  };

  const updateField = (field: keyof MatterFormData, value: string | Date | undefined) => {
    setFormData((current) => ({ ...current, [field]: value }));

    const errorField =
      field === 'clientId'
        ? 'client_id'
        : field === 'matterType'
          ? 'matter_type'
          : field === 'referenceNo'
            ? 'reference_no'
            : field;

    if (errorField in errors) {
      setErrors((current) => ({ ...current, [errorField]: undefined }));
    }
  };

  const handleCancel = () => {
    if (isEditMode && matterId) {
      navigate(`/matters/${matterId}`);
      return;
    }
    navigate('/matters');
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (submittingRef.current) return;

    const validationErrors = validateForm(formData);
    if (Object.keys(validationErrors).length > 0) {
      setErrors(validationErrors);
      return;
    }

    const payload: MatterUpsertPayload = {
      title: formData.title.trim(),
      client_id: formData.clientId,
      matter_type: formData.matterType as MatterUpsertPayload['matter_type'],
      description: formData.description.trim() || undefined,
      assigned_to: formData.assignedTo === 'none' ? undefined : formData.assignedTo,
      target_close_at: formData.targetCloseDate?.toISOString(),
      // Blank strings clear a court field on edit; the backend stores them as empty.
      suit_no: formData.suitNo.trim(),
      court: formData.court.trim(),
      court_division: formData.courtDivision.trim(),
      judge: formData.judge.trim(),
      opposing_party: formData.opposingParty.trim(),
      opposing_counsel: formData.opposingCounsel.trim(),
    };
    if (isEditMode && formData.referenceNo.trim()) {
      payload.reference_no = formData.referenceNo.trim();
    }

    submittingRef.current = true;
    setIsSaving(true);
    try {
      if (isEditMode && matterId) {
        const updatedMatter = await updateMatter(matterId, payload);
        toast.success(`"${updatedMatter.title}" has been updated successfully.`);
        navigate(`/matters/${updatedMatter.id}`);
      } else {
        const createdMatter = await createMatter({ ...payload, idempotency_key: idempotencyKeyRef.current });
        toast.success(`"${createdMatter.title}" has been created successfully.`);
        navigate(`/matters/${createdMatter.id}`);
      }
    } catch (err) {
      handleApiError(err, 'Unable to save matter right now.');
    } finally {
      submittingRef.current = false;
      setIsSaving(false);
    }
  };

  if (isBootstrapping) {
    return (
      <div className="mx-auto max-w-2xl space-y-6">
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
            <h1 className="page-title">{pageTitle}</h1>
            <p className="page-description">Loading matter details...</p>
          </div>
        </div>
        <Card className="shadow-sm">
          <CardContent className="flex items-center gap-3 py-10">
            <Loader2 className="h-5 w-5 animate-spin text-emerald-600" />
            <span className="text-sm text-slate-600 dark:text-slate-400">
              Fetching clients, assignees, and matter details.
            </span>
          </CardContent>
        </Card>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="mx-auto max-w-2xl space-y-6">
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
            <h1 className="page-title">{pageTitle}</h1>
            <p className="page-description">{pageDescription}</p>
          </div>
        </div>
        <Card className="shadow-sm">
          <CardContent className="space-y-4 py-8">
            <p className="text-sm text-slate-600 dark:text-slate-400">{loadError}</p>
            <Button variant="outline" onClick={() => navigate('/matters')}>
              Back to Matters
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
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
          <h1 className="page-title">{pageTitle}</h1>
          <p className="page-description">{pageDescription}</p>
        </div>
      </div>

      <Card className="shadow-sm">
        <CardHeader className="pb-0">
          <CardTitle className="text-base font-semibold">
            {isEditMode ? 'Matter Information' : 'Matter Details'}
          </CardTitle>
        </CardHeader>
        <CardContent className="pt-6">
          <form onSubmit={handleSubmit} className="space-y-5">
            <div className="space-y-2">
              <Label htmlFor="title">
                Title <span className="text-red-500">*</span>
              </Label>
              <Input
                id="title"
                placeholder="e.g. Kestrel Capital v. Harbourline Finance — Loan Recovery"
                value={formData.title}
                onChange={(event) => updateField('title', event.target.value)}
                className={cn(
                  'h-10',
                  errors.title && 'border-red-300 focus-visible:ring-red-300'
                )}
              />
              {errors.title && <p className="text-sm text-red-500">{errors.title}</p>}
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="matter-client">
                  Client <span className="text-red-500">*</span>
                </Label>
                <Select
                  value={formData.clientId}
                  onValueChange={(value) => {
                    if (value === '__new_client__') {
                      setQuickClientOpen(true);
                      return;
                    }
                    updateField('clientId', value);
                  }}
                >
                  <SelectTrigger id="matter-client" className={cn('h-10', errors.client_id && 'border-red-300')}>
                    <SelectValue placeholder={clients.length ? 'Select client' : 'No clients yet'} />
                  </SelectTrigger>
                  <SelectContent>
                    {clients.map((client) => (
                      <SelectItem key={client.id} value={client.id}>
                        {client.name}
                      </SelectItem>
                    ))}
                    <SelectItem value="__new_client__" className="font-medium text-emerald-700 dark:text-emerald-400">
                      + New client
                    </SelectItem>
                  </SelectContent>
                </Select>
                {errors.client_id && <p className="text-sm text-red-500">{errors.client_id}</p>}
              </div>

              <div className="space-y-2">
                <Label htmlFor="matter-type">
                  Matter Type <span className="text-red-500">*</span>
                </Label>
                <Select value={formData.matterType} onValueChange={(value) => updateField('matterType', value)}>
                  <SelectTrigger id="matter-type" className={cn('h-10', errors.matter_type && 'border-red-300')}>
                    <SelectValue placeholder="Select type" />
                  </SelectTrigger>
                  <SelectContent>
                    {MATTER_TYPE_OPTIONS.map((option) => (
                      <SelectItem key={option.value} value={option.value}>
                        {option.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {errors.matter_type && <p className="text-sm text-red-500">{errors.matter_type}</p>}
              </div>
            </div>

            {courtFieldsVisible ? (
              <fieldset className="space-y-4 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
                <legend className="flex items-center gap-1.5 px-1 text-sm font-medium text-slate-700 dark:text-slate-300">
                  <Gavel className="h-4 w-4" aria-hidden="true" />
                  Court details
                </legend>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Optional. The Suit No. shows under the matter title and can be searched.
                </p>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  {COURT_FIELDS.map(({ key, label, placeholder }) => (
                    <div key={key} className="space-y-2">
                      <Label htmlFor={`matter-${key}`}>{label}</Label>
                      <Input
                        id={`matter-${key}`}
                        placeholder={placeholder}
                        value={formData[key]}
                        maxLength={key === 'suitNo' ? 100 : 255}
                        onChange={(event) => updateField(key, event.target.value)}
                        className="h-10"
                      />
                    </div>
                  ))}
                </div>
              </fieldset>
            ) : (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-9"
                onClick={() => setShowCourtFields(true)}
              >
                <Gavel className="mr-1.5 h-4 w-4" aria-hidden="true" />
                Add court details
              </Button>
            )}

            {isEditMode && (
              <div className="space-y-2">
                <Label htmlFor="matter-reference">Reference / file number</Label>
                <Input
                  id="matter-reference"
                  value={formData.referenceNo}
                  maxLength={50}
                  onChange={(event) => updateField('referenceNo', event.target.value)}
                  className={cn('h-10 font-mono', errors.reference_no && 'border-red-300')}
                />
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Use your chambers&apos; own file number if you have one. It must be unique in your firm.
                </p>
                {errors.reference_no && <p className="text-sm text-red-500">{errors.reference_no}</p>}
              </div>
            )}

            <div className="space-y-2">
              <Label htmlFor="description">Description</Label>
              <Textarea
                id="description"
                placeholder="Brief description of the matter..."
                value={formData.description}
                onChange={(event) => updateField('description', event.target.value)}
                className="min-h-[100px] resize-y"
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="matter-assignee">Assigned To</Label>
                <Select value={formData.assignedTo} onValueChange={(value) => updateField('assignedTo', value)}>
                  <SelectTrigger id="matter-assignee" className="h-10">
                    <SelectValue placeholder="Unassigned" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">Unassigned</SelectItem>
                    {members.map((member) => (
                      <SelectItem key={member.id} value={member.id}>
                        {member.full_name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-2">
                <Label htmlFor="matter-target-close">Target Close Date</Label>
                <Popover>
                  <PopoverTrigger asChild>
                    <Button
                      id="matter-target-close"
                      type="button"
                      variant="outline"
                      className={cn(
                        'h-10 w-full justify-start text-left font-normal',
                        !formData.targetCloseDate && 'text-muted-foreground'
                      )}
                    >
                      <CalendarIcon className="mr-2 h-4 w-4" />
                      {formData.targetCloseDate
                        ? formData.targetCloseDate.toLocaleDateString('en-NG', {
                            year: 'numeric',
                            month: 'short',
                            day: 'numeric',
                          })
                        : 'Pick a date'}
                    </Button>
                  </PopoverTrigger>
                  <PopoverContent className="w-auto p-0" align="start">
                    <Calendar
                      mode="single"
                      selected={formData.targetCloseDate}
                      onSelect={(value) => updateField('targetCloseDate', value)}
                    />
                  </PopoverContent>
                </Popover>
              </div>
            </div>

            <div className="flex flex-col-reverse gap-3 border-t border-slate-100 pt-2 dark:border-slate-800 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" onClick={handleCancel} className="h-10">
                <X className="mr-2 h-4 w-4" />
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={isSaving}
                className="h-10 bg-emerald-600 text-white shadow-sm hover:bg-emerald-700"
              >
                {isSaving ? (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                    Saving...
                  </>
                ) : (
                  <>
                    <Save className="mr-2 h-4 w-4" />
                    {isEditMode ? 'Update Matter' : 'Create Matter'}
                  </>
                )}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Dialog open={quickClientOpen} onOpenChange={setQuickClientOpen}>
        <DialogContent className="sm:max-w-[440px]">
          <DialogHeader>
            <DialogTitle>New client</DialogTitle>
            <DialogDescription>
              Add the name now; you can fill in email, address and tax details later.
            </DialogDescription>
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              event.stopPropagation();
              void handleQuickClient();
            }}
          >
            <div className="space-y-2">
              <Label htmlFor="quick-client-name">Client name</Label>
              <Input
                id="quick-client-name"
                autoFocus
                value={quickClientName}
                onChange={(event) => setQuickClientName(event.target.value)}
                placeholder="e.g. Okafor Holdings Ltd or Mrs Ngozi Okafor"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="quick-client-phone">Phone (optional)</Label>
              <Input
                id="quick-client-phone"
                type="tel"
                inputMode="tel"
                value={quickClientPhone}
                onChange={(event) => setQuickClientPhone(event.target.value)}
                placeholder="e.g. 0803 123 4567"
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setQuickClientOpen(false)}>
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={quickClientSaving || quickClientName.trim().length < 2}
                className="bg-emerald-600 text-white hover:bg-emerald-700"
              >
                {quickClientSaving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Plus className="mr-2 h-4 w-4" />}
                Add client
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export default MatterFormPage;
