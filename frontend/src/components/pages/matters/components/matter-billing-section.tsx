'use client';

import React, { useEffect, useState } from 'react';
import { ChevronRight, Loader2, Plus, Receipt, ScrollText, ShieldAlert, Trash2, FileText } from 'lucide-react';
import { toast } from 'sonner';
import { cn, formatNaira } from '@/lib/utils';
import { navigate } from '@/lib/router';
import { useAuthStore } from '@/lib/auth-store';
import { UserRole } from '@/lib/types';
import { handleApiError } from '@/lib/error-utils';
import { formatCalendarDate, formatFirmDate, firmTodayInput } from '@/lib/datetime';
import {
  listFeeArrangements,
  createFeeArrangement,
  type BackendFeeArrangement,
  type FeeArrangementType,
} from '@/lib/api/fee-arrangements';
import {
  listDisbursements,
  createDisbursement,
  deleteDisbursement,
  type BackendDisbursement,
  type DisbursementType,
} from '@/lib/api/disbursements';
import { listInvoices, type BackendInvoice } from '@/lib/api/invoices';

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
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { ListSkeleton } from '@/components/shared/list-skeleton';

import { InvoiceStatusBadge } from '@/components/pages/invoices/components/invoice-status-badge';
import { NewInvoiceDialog } from '@/components/pages/invoices/components/new-invoice-dialog';

const FEE_ARRANGEMENT_LABELS: Record<FeeArrangementType, string> = {
  fixed: 'Fixed fee',
  retainer: 'Retainer',
  scale: 'Scale fee',
  milestone: 'Milestone',
  recovery: 'Recovery (contingency)',
  appearance: 'Per appearance',
};

const DISBURSEMENT_LABELS: Record<DisbursementType, string> = {
  agency: 'Paid for the client (no VAT)',
  recharge: 'Recharged cost (VAT added)',
};

const DISBURSEMENT_SHORT: Record<DisbursementType, string> = {
  agency: 'Paid for client',
  recharge: 'Recharge',
};

export function MatterBillingSection({
  matterId,
  client,
}: {
  matterId: string;
  /** The matter's client, so a new invoice is made out to them without asking. */
  client?: { id: string; name: string } | null;
}) {
  const { user } = useAuthStore();
  const isAdmin = user?.role === UserRole.ADMIN;

  if (!isAdmin) {
    return (
      <Card className="shadow-sm lg:col-span-2">
        <CardContent className="flex items-center gap-3 p-6 text-sm text-slate-500">
          <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
          Only admins in your firm can see fees, disbursements and invoices.
        </CardContent>
      </Card>
    );
  }

  return (
    <>
      <FeeArrangementCard matterId={matterId} />
      <DisbursementsCard matterId={matterId} />
      <MatterInvoicesCard matterId={matterId} client={client} />
    </>
  );
}

function SectionHeader({
  icon: Icon,
  title,
  action,
}: {
  icon: React.ElementType;
  title: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-center gap-2">
        <Icon className="h-4 w-4 text-slate-500" aria-hidden="true" />
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">{title}</h3>
      </div>
      {action}
    </div>
  );
}

// ============================================================================
// Fee arrangement
// ============================================================================

function FeeArrangementCard({ matterId }: { matterId: string }) {
  const [arrangements, setArrangements] = useState<BackendFeeArrangement[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [type, setType] = useState<FeeArrangementType>('fixed');
  const [amountNaira, setAmountNaira] = useState('');
  const [description, setDescription] = useState('');

  const load = React.useCallback(() => {
    setIsLoading(true);
    listFeeArrangements(matterId)
      .then(setArrangements)
      .catch((err) => handleApiError(err, 'Unable to load the fee arrangement.'))
      .finally(() => setIsLoading(false));
  }, [matterId]);

  useEffect(() => {
    load();
  }, [load]);

  const active = arrangements.find((a) => a.is_active);
  const usesAmount = type === 'fixed' || type === 'retainer' || type === 'scale';
  const canSave = usesAmount ? Number(amountNaira) > 0 : !!description.trim();

  const openForm = () => {
    setType(active?.type ?? 'fixed');
    setAmountNaira('');
    setDescription('');
    setFormOpen(true);
  };

  const handleCreate = async () => {
    if (!canSave) return;
    setSaving(true);
    try {
      const params: Record<string, unknown> = usesAmount
        ? { amount_kobo: Math.round((Number(amountNaira) || 0) * 100) }
        : { description: description.trim() };
      await createFeeArrangement(matterId, { type, params });
      toast.success('Fee arrangement saved.');
      setFormOpen(false);
      load();
    } catch (err) {
      handleApiError(err, 'Unable to save fee arrangement.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card className="shadow-sm lg:col-span-2">
      <CardContent className="space-y-4 p-4 sm:p-6">
        <SectionHeader
          icon={ScrollText}
          title="Fee arrangement"
          action={
            !isLoading && (
              <Button size="sm" variant="outline" className="h-8 text-xs" onClick={openForm}>
                {active ? 'Change' : (
                  <>
                    <Plus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                    Set fee arrangement
                  </>
                )}
              </Button>
            )
          }
        />

        {isLoading ? (
          <ListSkeleton rows={1} label="Loading fee arrangement" />
        ) : active ? (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm dark:border-emerald-800 dark:bg-emerald-950/20">
            <p className="font-medium text-emerald-800 dark:text-emerald-300">{FEE_ARRANGEMENT_LABELS[active.type]}</p>
            <p className="mt-0.5 text-sm text-emerald-700 dark:text-emerald-400">
              {typeof active.params.amount_kobo === 'number'
                ? formatNaira(active.params.amount_kobo)
                : String(active.params.description || '')}
            </p>
          </div>
        ) : (
          <p className="text-sm text-slate-500">No fee arrangement set for this matter yet.</p>
        )}
      </CardContent>

      <Dialog open={formOpen} onOpenChange={setFormOpen}>
        <DialogContent className="sm:max-w-[480px]">
          <DialogHeader>
            <DialogTitle>{active ? 'Change fee arrangement' : 'Set fee arrangement'}</DialogTitle>
            {active && (
              <DialogDescription>The new arrangement replaces the current one for future invoices.</DialogDescription>
            )}
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              void handleCreate();
            }}
          >
            <div className="space-y-2">
              <Label htmlFor="fee-type">Type</Label>
              <Select value={type} onValueChange={(v) => setType(v as FeeArrangementType)}>
                <SelectTrigger id="fee-type">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(FEE_ARRANGEMENT_LABELS).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            {usesAmount ? (
              <div className="space-y-2">
                <Label htmlFor="fee-amount">Amount (₦)</Label>
                <Input
                  id="fee-amount"
                  type="number"
                  inputMode="decimal"
                  step="0.01"
                  min="0"
                  value={amountNaira}
                  onChange={(e) => setAmountNaira(e.target.value)}
                />
              </div>
            ) : (
              <div className="space-y-2">
                <Label htmlFor="fee-description">How the fee works</Label>
                <Textarea
                  id="fee-description"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  rows={3}
                  placeholder="For example: 10% of any sum recovered"
                />
              </div>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setFormOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving || !canSave} className="bg-emerald-600 text-white hover:bg-emerald-700">
                {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
                Save
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

// ============================================================================
// Disbursements
// ============================================================================

function DisbursementsCard({ matterId }: { matterId: string }) {
  const [disbursements, setDisbursements] = useState<BackendDisbursement[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [type, setType] = useState<DisbursementType>('agency');
  const [description, setDescription] = useState('');
  const [amountNaira, setAmountNaira] = useState('');
  const [incurredAt, setIncurredAt] = useState(firmTodayInput);

  const load = React.useCallback(() => {
    setIsLoading(true);
    listDisbursements(matterId)
      .then(setDisbursements)
      .catch((err) => handleApiError(err, 'Unable to load disbursements.'))
      .finally(() => setIsLoading(false));
  }, [matterId]);

  useEffect(() => {
    load();
  }, [load]);

  const openForm = () => {
    setType('agency');
    setDescription('');
    setAmountNaira('');
    setIncurredAt(firmTodayInput());
    setFormOpen(true);
  };

  const canSave = !!description.trim() && Number(amountNaira) > 0 && !!incurredAt;

  const handleCreate = async () => {
    if (!canSave) return;
    setSaving(true);
    try {
      await createDisbursement(matterId, {
        type,
        description: description.trim(),
        amount_kobo: Math.round(Number(amountNaira) * 100),
        incurred_at: incurredAt,
      });
      toast.success('Disbursement recorded.');
      setFormOpen(false);
      load();
    } catch (err) {
      handleApiError(err, 'Unable to record disbursement.');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: string) => {
    setDeletingId(id);
    try {
      await deleteDisbursement(matterId, id);
      toast.success('Disbursement removed.');
      load();
    } catch (err) {
      handleApiError(err, 'Unable to remove disbursement.');
    } finally {
      setDeletingId(null);
    }
  };

  const unbilledKobo = disbursements.filter((d) => !d.invoiced).reduce((sum, d) => sum + d.amount_kobo, 0);

  return (
    <Card className="shadow-sm lg:col-span-2">
      <CardContent className="space-y-4 p-4 sm:p-6">
        <SectionHeader
          icon={Receipt}
          title="Disbursements"
          action={
            <Button size="sm" className="h-8 bg-emerald-600 text-xs text-white hover:bg-emerald-700" onClick={openForm}>
              <Plus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
              Add disbursement
            </Button>
          }
        />

        {isLoading ? (
          <ListSkeleton rows={2} label="Loading disbursements" />
        ) : disbursements.length === 0 ? (
          <p className="text-sm text-slate-500">No disbursements recorded yet.</p>
        ) : (
          <>
            {unbilledKobo > 0 && (
              <p className="text-xs text-slate-500">
                Not yet invoiced: <span className="font-medium text-slate-700 dark:text-slate-300">{formatNaira(unbilledKobo)}</span>
              </p>
            )}
            <div className="space-y-2">
              {disbursements.map((d) => (
                <div
                  key={d.id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-slate-100 p-3 text-sm dark:border-slate-800"
                >
                  <div className="min-w-0">
                    <p className="truncate font-medium">{d.description}</p>
                    <p className="text-xs text-slate-500">
                      {formatNaira(d.amount_kobo)} · {formatCalendarDate(d.incurred_at)} · {DISBURSEMENT_SHORT[d.type] ?? d.type}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Badge variant="outline" className={cn('text-xs', d.invoiced && 'border-emerald-200 text-emerald-700')}>
                      {d.invoiced ? 'Invoiced' : 'Not invoiced'}
                    </Badge>
                    {!d.invoiced && (
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-8 w-8 text-red-500 hover:text-red-600"
                        aria-label={`Remove disbursement: ${d.description}`}
                        disabled={deletingId === d.id}
                        onClick={() => void handleDelete(d.id)}
                      >
                        {deletingId === d.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Trash2 className="h-3.5 w-3.5" />
                        )}
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </CardContent>

      <Dialog open={formOpen} onOpenChange={setFormOpen}>
        <DialogContent className="sm:max-w-[480px]">
          <DialogHeader>
            <DialogTitle>Add disbursement</DialogTitle>
            <DialogDescription>Money spent on this matter that you will bill to the client.</DialogDescription>
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              void handleCreate();
            }}
          >
            <div className="space-y-2">
              <Label htmlFor="disb-description">What it was for</Label>
              <Input
                id="disb-description"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Filing fee, service of process, courier..."
              />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="disb-amount">Amount (₦)</Label>
                <Input
                  id="disb-amount"
                  type="number"
                  inputMode="decimal"
                  step="0.01"
                  min="0"
                  value={amountNaira}
                  onChange={(e) => setAmountNaira(e.target.value)}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="disb-date">Date paid</Label>
                <Input id="disb-date" type="date" value={incurredAt} onChange={(e) => setIncurredAt(e.target.value)} />
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="disb-type">Kind</Label>
              <Select value={type} onValueChange={(v) => setType(v as DisbursementType)}>
                <SelectTrigger id="disb-type">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(DISBURSEMENT_LABELS).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-slate-500">
                Use &ldquo;Paid for the client&rdquo; for court fees and other costs you pay on the client&apos;s behalf. Use
                &ldquo;Recharged cost&rdquo; for your own costs, like printing or travel, which carry VAT.
              </p>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setFormOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving || !canSave} className="bg-emerald-600 text-white hover:bg-emerald-700">
                {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
                Save
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

// ============================================================================
// Invoices covering this matter (read-only)
// ============================================================================

function MatterInvoicesCard({
  matterId,
  client,
}: {
  matterId: string;
  client?: { id: string; name: string } | null;
}) {
  const [invoices, setInvoices] = useState<BackendInvoice[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [newOpen, setNewOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    listInvoices({ matter_id: matterId, page_size: 50 })
      .then((res) => {
        if (!cancelled) setInvoices(res.items);
      })
      .catch((err) => handleApiError(err, 'Unable to load invoices.'))
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [matterId]);

  return (
    <Card className="shadow-sm lg:col-span-2">
      <CardContent className="space-y-3 p-4 sm:p-6">
        <SectionHeader
          icon={FileText}
          title="Invoices"
          action={
            client ? (
              <Button size="sm" variant="outline" className="h-8 text-xs" onClick={() => setNewOpen(true)}>
                <Plus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                New invoice
              </Button>
            ) : null
          }
        />
        {isLoading ? (
          <ListSkeleton rows={2} label="Loading invoices" />
        ) : invoices.length === 0 ? (
          <p className="text-sm text-slate-500">No invoices for this matter yet.</p>
        ) : (
          <div className="space-y-2">
            {invoices.map((inv) => {
              const isDraft = inv.status === 'draft' || !inv.number;
              return (
                <button
                  key={inv.id}
                  type="button"
                  onClick={() => navigate(`/admin/invoices/${inv.id}`)}
                  className="flex w-full items-center justify-between gap-3 rounded-lg border border-slate-100 p-3 text-left text-sm hover:border-emerald-200 hover:bg-emerald-50/50 dark:border-slate-800 dark:hover:border-emerald-800"
                >
                  <div className="min-w-0">
                    <p className="font-medium">{inv.number || 'Draft invoice'}</p>
                    <p className="text-xs text-slate-500">
                      {formatNaira(inv.net_payable_kobo, inv.currency)} payable ·{' '}
                      {isDraft
                        ? `Created ${formatFirmDate(inv.created_at)}`
                        : `Issued ${formatCalendarDate(inv.issue_date)}`}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <InvoiceStatusBadge status={inv.status} />
                    <ChevronRight className="h-4 w-4 text-slate-400" aria-hidden="true" />
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </CardContent>
      {client && (
        <NewInvoiceDialog
          open={newOpen}
          onOpenChange={setNewOpen}
          clients={[]}
          fixedClient={client}
          onCreated={(invoice) => navigate(`/admin/invoices/${invoice.id}`)}
        />
      )}
    </Card>
  );
}
