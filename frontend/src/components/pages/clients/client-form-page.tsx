'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Loader2, Save, X } from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { navigate, useCurrentRoute, useRouteParams } from '@/lib/router';
import { ApiClientError } from '@/lib/api-client';
import { handleApiError, extractErrorMessage } from '@/lib/error-utils';
import {
  createClient,
  getClient,
  updateClient,
  type BackendClient,
  type ClientType,
  type ClientUpsertPayload,
} from '@/lib/api/clients';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Checkbox } from '@/components/ui/checkbox';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

interface FormErrors {
  name?: string;
  email?: string;
}

interface ClientFormData {
  name: string;
  email: string;
  phone: string;
  address: string;
  notes: string;
  client_type: ClientType;
  tin: string;
  vat_registered: boolean;
  billing_address: string;
}

function validateForm(data: ClientUpsertPayload): FormErrors {
  const errors: FormErrors = {};

  if (!data.name.trim()) {
    errors.name = 'Client name is required';
  } else if (data.name.trim().length < 2) {
    errors.name = 'Client name must be at least 2 characters';
  }

  if (data.email && data.email.trim()) {
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(data.email.trim())) {
      errors.email = 'Please enter a valid email address';
    }
  }

  return errors;
}

function mapClientToFormData(client?: BackendClient | null): ClientFormData {
  return {
    name: client?.name ?? '',
    email: client?.email ?? '',
    phone: client?.phone ?? '',
    address: client?.address ?? '',
    notes: client?.notes ?? '',
    client_type: client?.client_type ?? 'individual',
    tin: client?.tin ?? '',
    vat_registered: client?.vat_registered ?? false,
    billing_address: client?.billing_address ?? '',
  };
}

export function ClientFormPage() {
  const route = useCurrentRoute();
  const params = useRouteParams();
  const isEditMode = route.includes('/edit');
  const clientId = params.id;

  const [existingClient, setExistingClient] = useState<BackendClient | null>(null);
  const [isBootstrapping, setIsBootstrapping] = useState(isEditMode);
  const [isSaving, setIsSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isDirty, setIsDirty] = useState(false);
  const [errors, setErrors] = useState<FormErrors>({});
  const [formData, setFormData] = useState<ClientFormData>(() => mapClientToFormData());
  // Guards against a second submission landing before React re-renders the
  // disabled button (fast double-click, or a retry after a network error
  // made the first request look like it failed).
  const submittingRef = useRef(false);
  // Stable for the lifetime of this create form — a retry reuses the same
  // key so the backend returns the original row instead of a duplicate.
  const idempotencyKeyRef = useRef<string>(crypto.randomUUID());

  useEffect(() => {
    if (!isEditMode || !clientId) {
      setExistingClient(null);
      setFormData(mapClientToFormData());
      setIsBootstrapping(false);
      return;
    }

    let cancelled = false;

    async function loadClient() {
      setIsBootstrapping(true);
      setLoadError(null);
      try {
        const client = await getClient(clientId);
        if (!cancelled) {
          setExistingClient(client);
          setFormData(mapClientToFormData(client));
          setIsDirty(false);
        }
      } catch (err) {
        if (!cancelled) {
          setLoadError(extractErrorMessage(err, 'Unable to load this client.'));
        }
      } finally {
        if (!cancelled) {
          setIsBootstrapping(false);
        }
      }
    }

    loadClient();

    return () => {
      cancelled = true;
    };
  }, [clientId, isEditMode]);

  const pageTitle = isEditMode ? 'Edit Client' : 'New Client';
  const pageDescription = useMemo(() => {
    if (isEditMode) {
      return existingClient
        ? `Update information for ${existingClient.name}`
        : 'Update client information';
    }
    return 'Add a new client to your practice';
  }, [existingClient, isEditMode]);

  const updateField = (field: keyof ClientFormData, value: string) => {
    setFormData((current) => ({ ...current, [field]: value }));
    setIsDirty(true);

    if (errors[field as keyof FormErrors]) {
      setErrors((current) => ({ ...current, [field]: undefined }));
    }
  };

  const updateClientType = (value: ClientType) => {
    setFormData((current) => ({ ...current, client_type: value }));
    setIsDirty(true);
  };

  const updateVatRegistered = (value: boolean) => {
    setFormData((current) => ({ ...current, vat_registered: value }));
    setIsDirty(true);
  };

  const handleCancel = () => {
    if (isEditMode && clientId) {
      navigate(`/clients/${clientId}`);
      return;
    }
    navigate('/clients');
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (submittingRef.current) return;

    const payload: ClientUpsertPayload = {
      name: formData.name.trim(),
      email: formData.email.trim() || undefined,
      phone: formData.phone.trim() || undefined,
      address: formData.address.trim() || undefined,
      notes: formData.notes.trim() || undefined,
      client_type: formData.client_type,
      tin: formData.tin.trim() || undefined,
      vat_registered: formData.vat_registered,
      billing_address: formData.billing_address.trim() || undefined,
    };

    const validationErrors = validateForm(payload);
    if (Object.keys(validationErrors).length > 0) {
      setErrors(validationErrors);
      return;
    }

    submittingRef.current = true;
    setIsSaving(true);
    try {
      if (isEditMode && clientId) {
        const updatedClient = await updateClient(clientId, payload);
        toast.success(`"${updatedClient.name}" has been updated successfully.`);
        navigate(`/clients/${updatedClient.id}`);
      } else {
        const createdClient = await createClient({ ...payload, idempotency_key: idempotencyKeyRef.current });
        toast.success(`"${createdClient.name}" has been created successfully.`);
        navigate(`/clients/${createdClient.id}`);
      }
    } catch (err) {
      handleApiError(err, 'Unable to save client right now.');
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
            <p className="page-description">Loading client details...</p>
          </div>
        </div>
        <Card className="shadow-sm">
          <CardContent className="flex items-center gap-3 py-10">
            <Loader2 className="h-5 w-5 animate-spin text-emerald-600" />
            <span className="text-sm text-slate-600 dark:text-slate-400">
              Fetching the latest client record.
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
            <Button variant="outline" onClick={() => navigate('/clients')}>
              Back to Clients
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
            {isEditMode ? 'Client Information' : 'Client Details'}
          </CardTitle>
        </CardHeader>
        <CardContent className="pt-6">
          <form onSubmit={handleSubmit} className="space-y-5">
            <div className="space-y-2">
              <Label htmlFor="name">
                Client Name <span className="text-red-500">*</span>
              </Label>
              <Input
                id="name"
                placeholder="e.g. Kestrel Capital Plc"
                value={formData.name}
                onChange={(event) => updateField('name', event.target.value)}
                className={cn(
                  'h-10',
                  errors.name && 'border-red-300 focus-visible:ring-red-300'
                )}
              />
              {errors.name && <p className="text-sm text-red-500">{errors.name}</p>}
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="email">Email Address</Label>
                <Input
                  id="email"
                  type="email"
                  placeholder="legal@company.com"
                  value={formData.email}
                  onChange={(event) => updateField('email', event.target.value)}
                  className={cn(
                    'h-10',
                    errors.email && 'border-red-300 focus-visible:ring-red-300'
                  )}
                />
                {errors.email && <p className="text-sm text-red-500">{errors.email}</p>}
              </div>
              <div className="space-y-2">
                <Label htmlFor="phone">Phone Number</Label>
                <Input
                  id="phone"
                  type="tel"
                  placeholder="+234 1 234 5678"
                  value={formData.phone}
                  onChange={(event) => updateField('phone', event.target.value)}
                  className="h-10"
                />
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="address">Address</Label>
              <Textarea
                id="address"
                placeholder="Enter client address..."
                value={formData.address}
                onChange={(event) => updateField('address', event.target.value)}
                className="min-h-[80px] resize-y"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="notes">Notes</Label>
              <Textarea
                id="notes"
                placeholder="Any additional notes about this client..."
                value={formData.notes}
                onChange={(event) => updateField('notes', event.target.value)}
                className="min-h-[100px] resize-y"
              />
            </div>

            <div className="space-y-4 border-t border-slate-100 pt-4 dark:border-slate-800">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Invoicing</p>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="client-type">Client Type</Label>
                  <Select value={formData.client_type} onValueChange={(v) => updateClientType(v as ClientType)}>
                    <SelectTrigger id="client-type" className="h-10"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="individual">Individual</SelectItem>
                      <SelectItem value="corporate">Company or organisation</SelectItem>
                    </SelectContent>
                  </Select>
                  <p className="text-xs text-slate-400">
                    Companies deduct withholding tax (WHT) from every invoice. Individuals only deduct it once their bills from you pass ₦2 million in a month.
                  </p>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="tin">Tax Identification Number (TIN)</Label>
                  <Input id="tin" value={formData.tin} onChange={(event) => updateField('tin', event.target.value)} className="h-10" />
                </div>
              </div>
              <div className="space-y-2">
                <Label htmlFor="billing-address">Billing Address</Label>
                <Textarea
                  id="billing-address"
                  placeholder="Used on invoices, if different from the address above..."
                  value={formData.billing_address}
                  onChange={(event) => updateField('billing_address', event.target.value)}
                  className="min-h-[80px] resize-y"
                />
              </div>
              <label className="flex items-center gap-2 text-sm">
                <Checkbox checked={formData.vat_registered} onCheckedChange={(v) => updateVatRegistered(!!v)} />
                This client is registered for VAT
              </label>
            </div>

            <div className="flex flex-col-reverse gap-3 border-t border-slate-100 pt-2 dark:border-slate-800 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" onClick={handleCancel} className="h-10">
                <X className="mr-2 h-4 w-4" />
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={isSaving || (isEditMode && !isDirty)}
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
                    {isEditMode ? 'Update Client' : 'Create Client'}
                  </>
                )}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}

export default ClientFormPage;
