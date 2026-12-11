'use client';

import React, { useEffect, useState } from 'react';
import {
  ArrowLeft, Loader2, Plus, Pencil, Trash2, Download, Send, Ban, FileCheck, ShieldAlert, Wallet, Mail,
  MessageCircle, MoreHorizontal,
} from 'lucide-react';
import { toast } from 'sonner';
import { cn, formatNaira } from '@/lib/utils';
import { navigate, useRouteParams } from '@/lib/router';
import { useAuthStore } from '@/lib/auth-store';
import { UserRole } from '@/lib/types';
import { handleApiError, extractErrorMessage } from '@/lib/error-utils';
import { formatCalendarDate, formatFirmDate, firmTodayInput } from '@/lib/datetime';
import {
  getInvoice, issueInvoice, voidInvoice, deleteInvoice, markServed, deleteLineItem, updateInvoice, getInvoicePdfBlob,
  sendInvoiceToClient,
  type BackendInvoice, type BackendInvoiceLineItem,
} from '@/lib/api/invoices';
import { listPayments, type BackendPayment } from '@/lib/api/invoice-payments';
import { listMatters, type BackendMatter } from '@/lib/api/matters';
import { getClient, type BackendClient } from '@/lib/api/clients';

import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Switch } from '@/components/ui/switch';
import { Input } from '@/components/ui/input';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

import { InvoiceStatusBadge } from './components/invoice-status-badge';
import { LineItemFormDialog } from './components/line-item-form-dialog';
import { PaymentFormDialog } from './components/payment-form-dialog';

function DetailRow({ label, value }: { label: string; value?: string | null }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-xs font-medium text-slate-400 dark:text-slate-500">{label}</span>
      <span className="text-sm text-slate-700 dark:text-slate-300">{value || '—'}</span>
    </div>
  );
}

// Recommended rates (must match backend/app/services/tax_engine.py) — used
// only as a placeholder when there's no base yet to derive a real percentage from.
const DEFAULT_VAT_PERCENT = 7.5;
const DEFAULT_WHT_PERCENT = 5;

function vatableBaseKobo(inv: BackendInvoice): number {
  return inv.line_items.filter((li) => li.is_vatable).reduce((sum, li) => sum + li.amount_kobo, 0);
}

function whtBaseKobo(inv: BackendInvoice): number {
  return inv.line_items
    .filter((li) => li.kind === 'professional_fee' && li.is_wht_applicable)
    .reduce((sum, li) => sum + li.amount_kobo, 0);
}

/** A Nigerian phone number in the form WhatsApp links need: 2348012345678. */
function whatsAppNumber(phone?: string | null): string {
  if (!phone) return '';
  let digits = phone.replace(/[^0-9]/g, '');
  if (digits.startsWith('00')) digits = digits.slice(2);
  if (digits.startsWith('0') && digits.length === 11) digits = `234${digits.slice(1)}`;
  return digits.length >= 10 ? digits : '';
}

function percentFromKobo(amountKobo: number, baseKobo: number, fallbackPercent: number): string {
  if (baseKobo <= 0) return fallbackPercent.toFixed(2);
  return ((amountKobo / baseKobo) * 100).toFixed(2);
}

export function InvoiceDetailPage() {
  const params = useRouteParams();
  const invoiceId = params.id;
  const { user } = useAuthStore();
  const isAdmin = user?.role === UserRole.ADMIN;

  const [invoice, setInvoice] = useState<BackendInvoice | null>(null);
  const [client, setClient] = useState<BackendClient | null>(null);
  const [matters, setMatters] = useState<BackendMatter[]>([]);
  const [payments, setPayments] = useState<BackendPayment[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [showLineItemDialog, setShowLineItemDialog] = useState(false);
  const [editingLineItem, setEditingLineItem] = useState<BackendInvoiceLineItem | null>(null);
  const [showPaymentDialog, setShowPaymentDialog] = useState(false);
  const [showVoidDialog, setShowVoidDialog] = useState(false);
  const [voidReason, setVoidReason] = useState('');
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);
  const [showServedDialog, setShowServedDialog] = useState(false);
  const [servedAtInput, setServedAtInput] = useState(firmTodayInput);
  const [showIssueDialog, setShowIssueDialog] = useState(false);
  const [showSendDialog, setShowSendDialog] = useState(false);
  const [sendTo, setSendTo] = useState('');
  const [sendMessage, setSendMessage] = useState('');
  const [vatOverride, setVatOverride] = useState('');
  const [whtOverride, setWhtOverride] = useState('');
  const [dueDateInput, setDueDateInput] = useState('');
  const [notesInput, setNotesInput] = useState('');

  const syncTaxOverrideInputs = (inv: BackendInvoice) => {
    setVatOverride(percentFromKobo(inv.vat_kobo, vatableBaseKobo(inv), DEFAULT_VAT_PERCENT));
    setWhtOverride(percentFromKobo(inv.wht_kobo, whtBaseKobo(inv), DEFAULT_WHT_PERCENT));
  };

  const load = React.useCallback(async () => {
    if (!invoiceId || !isAdmin) { setIsLoading(false); return; }
    setIsLoading(true);
    setError(null);
    try {
      const inv = await getInvoice(invoiceId);
      // Only the invoice's own client's matters can be billed on it.
      const mattersRes = await listMatters({ client_id: inv.client_id, page_size: 100 });
      setInvoice(inv);
      setMatters(mattersRes.items);
      syncTaxOverrideInputs(inv);
      setDueDateInput(inv.due_date || '');
      setNotesInput(inv.notes || '');
      const [clientRes, paymentsRes] = await Promise.all([
        getClient(inv.client_id),
        listPayments(invoiceId),
      ]);
      setClient(clientRes);
      setPayments(paymentsRes);
    } catch (err) {
      setError(extractErrorMessage(err, 'Unable to load this invoice.'));
    } finally {
      setIsLoading(false);
    }
  }, [invoiceId, isAdmin]);

  useEffect(() => { void load(); }, [load]);

  const matterTitleById = React.useMemo(() => {
    const map = new Map<string, string>();
    matters.forEach((m) => map.set(m.id, m.title));
    return map;
  }, [matters]);

  if (!isAdmin) {
    return (
      <Card className="border-dashed">
        <CardContent className="flex flex-col items-center gap-3 py-16 text-center">
          <ShieldAlert className="h-8 w-8 text-slate-400" />
          <p className="text-sm font-medium text-slate-700 dark:text-slate-300">Admin access required</p>
        </CardContent>
      </Card>
    );
  }

  if (isLoading) {
    return (
      <Card className="border-dashed">
        <CardContent className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading invoice...
        </CardContent>
      </Card>
    );
  }

  if (error || !invoice) {
    return (
      <Card className="border-dashed">
        <CardContent className="flex flex-col items-center gap-3 py-16 text-center">
          <p className="text-sm font-medium text-slate-700 dark:text-slate-300">{error || 'Invoice not found.'}</p>
          <Button variant="outline" onClick={() => navigate('/admin/invoices')}>Back to Invoices</Button>
        </CardContent>
      </Card>
    );
  }

  const isDraft = invoice.status === 'draft';
  const canVoid = ['draft', 'sent', 'part_paid', 'overdue'].includes(invoice.status) && invoice.amount_paid_kobo === 0;
  const canDelete = isDraft && invoice.line_items.length === 0;
  const canRecordPayment = ['sent', 'part_paid', 'overdue'].includes(invoice.status);
  const canMarkServed = invoice.is_bill_of_charges && !isDraft && !invoice.served_at;
  const balanceDueKobo = invoice.net_payable_kobo - invoice.amount_paid_kobo;
  const currentVatBaseKobo = vatableBaseKobo(invoice);
  const currentWhtBaseKobo = whtBaseKobo(invoice);

  const handleIssue = async () => {
    setBusyAction('issue');
    try {
      const updated = await issueInvoice(invoice.id);
      setInvoice(updated);
      setShowIssueDialog(false);
      toast.success(`Invoice issued as ${updated.number}`, {
        action: { label: 'Send to client', onClick: () => openSendDialog() },
      });
    } catch (err) {
      handleApiError(err, 'Unable to issue invoice.');
    } finally {
      setBusyAction(null);
    }
  };

  const openSendDialog = () => {
    setSendTo(client?.email || '');
    setSendMessage('');
    setShowSendDialog(true);
  };

  const handleSend = async () => {
    const to = sendTo.trim();
    if (!to) return;
    setBusyAction('send');
    try {
      const result = await sendInvoiceToClient(invoice.id, { to, message: sendMessage.trim() || undefined });
      toast.success(`Invoice emailed to ${result.sent_to}`);
      setShowSendDialog(false);
    } catch (err) {
      handleApiError(err, 'Unable to email the invoice.');
    } finally {
      setBusyAction(null);
    }
  };

  const whatsAppHref = (() => {
    const amount = formatNaira(invoice.net_payable_kobo, invoice.currency);
    const due = invoice.due_date ? `, due ${formatCalendarDate(invoice.due_date)}` : '';
    const greeting = client?.name ? `Dear ${client.name}, ` : '';
    const text = `${greeting}please find our invoice ${invoice.number ?? ''} for ${amount}${due}. I will send the PDF here.`;
    const number = whatsAppNumber(client?.phone);
    return `https://wa.me/${number}?text=${encodeURIComponent(text)}`;
  })();

  const handleVoid = async () => {
    setBusyAction('void');
    try {
      const updated = await voidInvoice(invoice.id, voidReason.trim() || undefined);
      setInvoice(updated);
      toast.success('Invoice voided');
      setShowVoidDialog(false);
      setVoidReason('');
    } catch (err) {
      handleApiError(err, 'Unable to void invoice.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDelete = async () => {
    setBusyAction('delete');
    try {
      await deleteInvoice(invoice.id);
      toast.success('Empty draft invoice deleted');
      navigate('/admin/invoices');
    } catch (err) {
      handleApiError(err, 'Unable to delete this invoice.');
      setBusyAction(null);
    }
  };

  const handleMarkServed = async () => {
    setBusyAction('serve');
    try {
      // A date only: record noon UTC so it reads as the same day everywhere.
      const servedAtIso = servedAtInput ? `${servedAtInput}T12:00:00Z` : undefined;
      const updated = await markServed(invoice.id, servedAtIso);
      setInvoice(updated);
      toast.success('Marked as served');
      setShowServedDialog(false);
    } catch (err) {
      handleApiError(err, 'Unable to mark as served.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownloadPdf = async () => {
    setBusyAction('pdf');
    // Open the tab synchronously on the click so browsers don't treat the
    // later location assignment (after the await below) as a blocked popup.
    const pdfWindow = window.open('', '_blank');
    try {
      const blob = await getInvoicePdfBlob(invoice.id);
      const url = URL.createObjectURL(blob);
      if (pdfWindow) pdfWindow.location.href = url;
    } catch (err) {
      pdfWindow?.close();
      handleApiError(err, 'Unable to generate PDF.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteLineItem = async (lineItemId: string) => {
    setBusyAction(`delete-${lineItemId}`);
    try {
      const updated = await deleteLineItem(invoice.id, lineItemId);
      setInvoice(updated);
      syncTaxOverrideInputs(updated);
      toast.success('Line item removed');
    } catch (err) {
      handleApiError(err, 'Unable to remove line item.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleToggleTax = async (field: 'vat_enabled' | 'wht_enabled', value: boolean) => {
    setBusyAction(field);
    try {
      const updated = await updateInvoice(invoice.id, { [field]: value });
      setInvoice(updated);
      syncTaxOverrideInputs(updated);
    } catch (err) {
      handleApiError(err, 'Unable to update invoice.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleUpdateDueDate = async () => {
    setBusyAction('due_date');
    try {
      const updated = await updateInvoice(invoice.id, { due_date: dueDateInput || null });
      setInvoice(updated);
      toast.success('Due date updated');
    } catch (err) {
      handleApiError(err, 'Unable to update due date.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleUpdateNotes = async () => {
    setBusyAction('notes');
    try {
      const updated = await updateInvoice(invoice.id, { notes: notesInput.trim() || null });
      setInvoice(updated);
      toast.success('Notes updated');
    } catch (err) {
      handleApiError(err, 'Unable to update notes.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleApplyOverride = async (field: 'vat_kobo' | 'wht_kobo', percentStr: string) => {
    const percent = Number(percentStr);
    if (Number.isNaN(percent) || percent < 0) { toast.error('Enter a valid percentage.'); return; }
    const baseKobo = field === 'vat_kobo' ? currentVatBaseKobo : currentWhtBaseKobo;
    const overrideKobo = Math.round(baseKobo * (percent / 100));
    setBusyAction(field);
    try {
      const updated = await updateInvoice(invoice.id, { [field]: overrideKobo });
      setInvoice(updated);
      toast.success('Override applied');
    } catch (err) {
      handleApiError(err, 'Unable to apply override.');
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <Button variant="ghost" size="sm" className="mb-2 -ml-2 h-8 text-xs" onClick={() => navigate('/admin/invoices')}>
            <ArrowLeft className="mr-1 h-3.5 w-3.5" /> Back to Invoices
          </Button>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="page-title">{invoice.number || 'Draft Invoice'}</h1>
            <InvoiceStatusBadge status={invoice.status} />
          </div>
          <p className="page-description">
            {client?.name || 'Client'} ·{' '}
            {isDraft ? `Created ${formatFirmDate(invoice.created_at)}` : `Issued ${formatCalendarDate(invoice.issue_date)}`}
            {!isDraft && invoice.due_date && ` · Due ${formatCalendarDate(invoice.due_date)}`}
          </p>
          {isDraft && (
            <div className="mt-2 flex items-center gap-2">
              <Label htmlFor="invoice-due" className="text-xs font-normal text-slate-500">Due date</Label>
              <Input
                id="invoice-due"
                type="date"
                value={dueDateInput}
                onChange={(e) => setDueDateInput(e.target.value)}
                className="h-8 w-40 text-xs"
              />
              <Button
                size="sm" variant="outline" className="h-8 shrink-0 text-xs"
                disabled={busyAction === 'due_date' || dueDateInput === (invoice.due_date || '')}
                onClick={() => void handleUpdateDueDate()}
              >
                {busyAction === 'due_date' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Save'}
              </Button>
            </div>
          )}
          {invoice.matter_ids.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
              {invoice.matter_ids.map((id) => (
                <span key={id} className="rounded-full border border-slate-200 px-2 py-0.5 text-xs text-slate-600 dark:border-slate-700 dark:text-slate-400">
                  {matterTitleById.get(id) || id.slice(0, 8)}
                </span>
              ))}
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {isDraft && (
            <Button
              size="sm"
              disabled={busyAction === 'issue' || invoice.line_items.length === 0}
              onClick={() => setShowIssueDialog(true)}
              className="bg-emerald-600 hover:bg-emerald-700 text-white"
            >
              <Send className="mr-1.5 h-3.5 w-3.5" />
              Issue
            </Button>
          )}
          {!isDraft && invoice.status !== 'void' && (
            <>
              <Button size="sm" className="bg-emerald-600 hover:bg-emerald-700 text-white" onClick={openSendDialog}>
                <Mail className="mr-1.5 h-3.5 w-3.5" /> Send to client
              </Button>
              <Button size="sm" variant="outline" asChild>
                <a href={whatsAppHref} target="_blank" rel="noopener noreferrer">
                  <MessageCircle className="mr-1.5 h-3.5 w-3.5" /> WhatsApp
                </a>
              </Button>
            </>
          )}
          {canRecordPayment && (
            <Button size="sm" variant="outline" onClick={() => setShowPaymentDialog(true)}>
              <Wallet className="mr-1.5 h-3.5 w-3.5" /> Record Payment
            </Button>
          )}
          {canMarkServed && (
            <Button
              size="sm" variant="outline"
              onClick={() => { setServedAtInput(firmTodayInput()); setShowServedDialog(true); }}
            >
              <FileCheck className="mr-1.5 h-3.5 w-3.5" />
              Mark Served
            </Button>
          )}
          <Button size="sm" variant="outline" disabled={busyAction === 'pdf'} onClick={() => void handleDownloadPdf()}>
            {busyAction === 'pdf' ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Download className="mr-1.5 h-3.5 w-3.5" />}
            Download PDF
          </Button>
          {(canVoid || canDelete) && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button size="sm" variant="outline" aria-label="More invoice actions">
                  <MoreHorizontal className="h-4 w-4" />
                  <span className="ml-1.5 hidden sm:inline">More</span>
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-48">
                {canVoid && (
                  <DropdownMenuItem className="text-red-600 focus:text-red-700" onClick={() => setShowVoidDialog(true)}>
                    <Ban className="mr-2 h-4 w-4" /> Void invoice
                  </DropdownMenuItem>
                )}
                {canVoid && canDelete && <DropdownMenuSeparator />}
                {canDelete && (
                  <DropdownMenuItem className="text-red-600 focus:text-red-700" onClick={() => setShowDeleteDialog(true)}>
                    <Trash2 className="mr-2 h-4 w-4" /> Delete draft
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
      </div>

      {invoice.is_bill_of_charges && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-800 dark:bg-amber-950/20 dark:text-amber-300">
          Formal Bill of Charges.
          {invoice.served_at ? (
            <>
              {' '}Served {formatFirmDate(invoice.served_at)}.
              {invoice.eligible_to_sue_date && ` You can sue to recover it from ${formatCalendarDate(invoice.eligible_to_sue_date)}.`}
            </>
          ) : (
            ' Not yet marked as served.'
          )}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card className="shadow-sm lg:col-span-2">
          <CardContent className="p-6">
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">Line Items</h3>
              {isDraft && (
                <Button size="sm" className="h-8 text-xs bg-emerald-600 hover:bg-emerald-700 text-white" onClick={() => { setEditingLineItem(null); setShowLineItemDialog(true); }}>
                  <Plus className="mr-1 h-3.5 w-3.5" /> Add Line Item
                </Button>
              )}
            </div>
            {invoice.line_items.length === 0 ? (
              <p className="py-8 text-center text-sm text-slate-400">
                {isDraft ? 'No lines yet. Use Add Line Item to bill fees or disbursements.' : 'No line items.'}
              </p>
            ) : (
              <>
              <ul className="space-y-2 sm:hidden">
                {invoice.line_items.map((item) => (
                  <li key={item.id} className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-sm font-medium">{item.description}</p>
                        <p className="text-xs text-slate-500">
                          {item.kind.replace('_', ' ')}
                          {item.matter_id && matterTitleById.get(item.matter_id) ? ` · ${matterTitleById.get(item.matter_id)}` : ''}
                        </p>
                        {Number(item.quantity) !== 1 && (
                          <p className="text-xs text-slate-500">
                            {item.quantity} × {formatNaira(item.unit_amount_kobo, invoice.currency)}
                          </p>
                        )}
                      </div>
                      <p className="shrink-0 text-sm font-semibold tabular-nums">{formatNaira(item.amount_kobo, invoice.currency)}</p>
                    </div>
                    {isDraft && (
                      <div className="mt-2 flex justify-end gap-1">
                        <Button
                          size="sm" variant="ghost" className="h-8 text-xs"
                          onClick={() => { setEditingLineItem(item); setShowLineItemDialog(true); }}
                        >
                          <Pencil className="mr-1 h-3.5 w-3.5" /> Edit
                        </Button>
                        <Button
                          size="sm" variant="ghost" className="h-8 text-xs text-red-500 hover:text-red-600"
                          disabled={busyAction === `delete-${item.id}`}
                          onClick={() => void handleDeleteLineItem(item.id)}
                        >
                          {busyAction === `delete-${item.id}` ? <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" /> : <Trash2 className="mr-1 h-3.5 w-3.5" />}
                          Remove
                        </Button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              <div className="hidden overflow-x-auto sm:block">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Description</TableHead>
                      <TableHead>Matter</TableHead>
                      <TableHead className="text-right">Qty</TableHead>
                      <TableHead className="text-right">Unit</TableHead>
                      <TableHead className="text-right">Amount</TableHead>
                      {isDraft && <TableHead className="w-[80px]" />}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {invoice.line_items.map((item) => (
                      <TableRow key={item.id}>
                        <TableCell>
                          <p className="font-medium">{item.description}</p>
                          <p className="text-xs text-slate-400">{item.kind.replace('_', ' ')}</p>
                        </TableCell>
                        <TableCell className="text-sm text-slate-500">
                          {item.matter_id ? (matterTitleById.get(item.matter_id) || '—') : '—'}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">{item.quantity}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatNaira(item.unit_amount_kobo, invoice.currency)}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatNaira(item.amount_kobo, invoice.currency)}</TableCell>
                        {isDraft && (
                          <TableCell>
                            <div className="flex justify-end gap-1">
                              <Button size="icon" variant="ghost" className="h-7 w-7" aria-label={`Edit line: ${item.description}`} onClick={() => { setEditingLineItem(item); setShowLineItemDialog(true); }}>
                                <Pencil className="h-3.5 w-3.5" />
                              </Button>
                              <Button
                                size="icon" variant="ghost" className="h-7 w-7 text-red-500 hover:text-red-600"
                                aria-label={`Remove line: ${item.description}`}
                                disabled={busyAction === `delete-${item.id}`}
                                onClick={() => void handleDeleteLineItem(item.id)}
                              >
                                {busyAction === `delete-${item.id}` ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                              </Button>
                            </div>
                          </TableCell>
                        )}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              </>
            )}
          </CardContent>
        </Card>

        <Card className="shadow-sm">
          <CardContent className="space-y-4 p-6">
            <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">Tax</h3>
            <div className="flex items-center justify-between">
              <span className="text-sm text-slate-700 dark:text-slate-300">VAT enabled</span>
              <Switch aria-label="VAT enabled" checked={invoice.vat_enabled} disabled={!isDraft || busyAction === 'vat_enabled'} onCheckedChange={(v) => void handleToggleTax('vat_enabled', v)} />
            </div>
            {isDraft && (
              <div className="flex items-center gap-2">
                <div className="relative flex-1">
                  <Input aria-label="VAT rate override" type="number" step="0.01" min="0" value={vatOverride} onChange={(e) => setVatOverride(e.target.value)} className="h-8 pr-6 text-xs" />
                  <span className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-xs text-slate-400">%</span>
                </div>
                <Button size="sm" variant="outline" className="h-8 shrink-0 text-xs" disabled={busyAction === 'vat_kobo'} onClick={() => void handleApplyOverride('vat_kobo', vatOverride)}>
                  Override
                </Button>
              </div>
            )}
            <div className="flex items-center justify-between">
              <span className="text-sm text-slate-700 dark:text-slate-300">WHT enabled</span>
              <Switch aria-label="WHT enabled" checked={invoice.wht_enabled} disabled={!isDraft || busyAction === 'wht_enabled'} onCheckedChange={(v) => void handleToggleTax('wht_enabled', v)} />
            </div>
            {isDraft && (
              <div className="flex items-center gap-2">
                <div className="relative flex-1">
                  <Input aria-label="WHT rate override" type="number" step="0.01" min="0" value={whtOverride} onChange={(e) => setWhtOverride(e.target.value)} className="h-8 pr-6 text-xs" />
                  <span className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-xs text-slate-400">%</span>
                </div>
                <Button size="sm" variant="outline" className="h-8 shrink-0 text-xs" disabled={busyAction === 'wht_kobo'} onClick={() => void handleApplyOverride('wht_kobo', whtOverride)}>
                  Override
                </Button>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="shadow-sm">
          <CardContent className="space-y-2 p-6">
            <h3 className="mb-2 text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">Totals</h3>
            {[
              ['Subtotal', invoice.subtotal_kobo],
              ['Disbursements', invoice.disbursements_kobo],
              ['VAT', invoice.vat_kobo],
              ['Total', invoice.total_kobo],
              ['Less: WHT', invoice.wht_kobo],
            ].map(([label, kobo]) => (
              <div key={label as string} className="flex items-center justify-between text-sm">
                <span className="text-slate-500">{label}</span>
                <span className="tabular-nums">
                  {label === 'Less: WHT' && (kobo as number) > 0 ? '\u2212' : ''}
                  {formatNaira(kobo as number, invoice.currency)}
                </span>
              </div>
            ))}
            <div className="flex items-center justify-between border-t border-slate-200 pt-2 text-sm font-semibold dark:border-slate-700">
              <span>Net Payable</span>
              <span className="tabular-nums">{formatNaira(invoice.net_payable_kobo, invoice.currency)}</span>
            </div>
            <div className="flex items-center justify-between text-sm">
              <span className="text-slate-500">Amount Paid</span>
              <span className="tabular-nums">{formatNaira(invoice.amount_paid_kobo, invoice.currency)}</span>
            </div>
            <div className="flex items-center justify-between text-sm font-semibold">
              <span>Balance Due</span>
              <span className={cn('tabular-nums', balanceDueKobo > 0 && 'text-amber-600')}>{formatNaira(balanceDueKobo, invoice.currency)}</span>
            </div>
          </CardContent>
        </Card>

        <Card className="shadow-sm lg:col-span-2">
          <CardContent className="p-6">
            <h3 className="mb-4 text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">Payments</h3>
            {payments.length === 0 ? (
              <p className="text-sm text-slate-400">No payments recorded yet.</p>
            ) : (
              <div className="space-y-2">
                {payments.map((p) => (
                  <div key={p.id} className="flex items-center justify-between rounded-lg border border-slate-100 p-3 text-sm dark:border-slate-800">
                    <div>
                      <p className="font-medium">{formatNaira(p.amount_kobo, invoice.currency)}</p>
                      <p className="text-xs text-slate-400">{p.method.replace('_', ' ')} · {p.reference} · {formatFirmDate(p.paid_at)}</p>
                      {!!p.wht_withheld_kobo && (
                        <p className="text-xs text-slate-400">
                          WHT withheld {formatNaira(p.wht_withheld_kobo, invoice.currency)}
                          {p.wht_credit_note_received ? ' · credit note received' : ' · credit note pending'}
                        </p>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {(isDraft || invoice.notes) && (
          <Card className="shadow-sm lg:col-span-2">
            <CardContent className="space-y-2 p-6">
              <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-900 dark:text-slate-100">Notes</h3>
              {isDraft ? (
                <>
                  <Textarea value={notesInput} onChange={(e) => setNotesInput(e.target.value)} rows={3} placeholder="Internal notes about this invoice (not shown on the PDF)." />
                  <Button
                    size="sm" variant="outline" className="h-8 text-xs"
                    disabled={busyAction === 'notes' || notesInput.trim() === (invoice.notes || '')}
                    onClick={() => void handleUpdateNotes()}
                  >
                    {busyAction === 'notes' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Save'}
                  </Button>
                </>
              ) : (
                <p className="whitespace-pre-wrap text-sm text-slate-600 dark:text-slate-400">{invoice.notes}</p>
              )}
            </CardContent>
          </Card>
        )}
      </div>

      <LineItemFormDialog
        open={showLineItemDialog}
        onOpenChange={setShowLineItemDialog}
        invoiceId={invoice.id}
        matters={matters}
        lineItem={editingLineItem}
        onSave={(updated) => { setInvoice(updated); syncTaxOverrideInputs(updated); }}
      />

      <PaymentFormDialog
        open={showPaymentDialog}
        onOpenChange={setShowPaymentDialog}
        invoiceId={invoice.id}
        balanceDueKobo={balanceDueKobo}
        onSave={() => void load()}
      />

      <AlertDialog open={showIssueDialog} onOpenChange={setShowIssueDialog}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Issue this invoice to {client?.name || 'the client'}?</AlertDialogTitle>
            <AlertDialogDescription>
              Lawmate gives it the next invoice number. After that its lines can&apos;t be changed, only voided.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <dl className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-800">
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500">Client</dt>
              <dd className="text-right font-medium">{client?.name || 'Client'}</dd>
            </div>
            {invoice.matter_ids.length > 0 && (
              <div className="flex justify-between gap-3">
                <dt className="text-slate-500">{invoice.matter_ids.length === 1 ? 'Matter' : 'Matters'}</dt>
                <dd className="text-right">{invoice.matter_ids.map((id) => matterTitleById.get(id) || 'Matter').join(', ')}</dd>
              </div>
            )}
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500">Due</dt>
              <dd className="text-right">{invoice.due_date ? formatCalendarDate(invoice.due_date) : 'On receipt'}</dd>
            </div>
            <div className="flex justify-between gap-3 border-t border-slate-200 pt-2 dark:border-slate-800">
              <dt className="font-medium">Net payable</dt>
              <dd className="text-right font-semibold tabular-nums">{formatNaira(invoice.net_payable_kobo, invoice.currency)}</dd>
            </div>
          </dl>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busyAction === 'issue'}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-emerald-600 text-white hover:bg-emerald-700"
              disabled={busyAction === 'issue'}
              onClick={(event) => { event.preventDefault(); void handleIssue(); }}
            >
              {busyAction === 'issue' ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : null}
              Issue invoice
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <Dialog open={showSendDialog} onOpenChange={setShowSendDialog}>
        <DialogContent className="sm:max-w-[480px]">
          <DialogHeader>
            <DialogTitle>Email invoice {invoice.number}</DialogTitle>
            <DialogDescription>
              The client gets the invoice as a PDF. Their replies come to your email.
            </DialogDescription>
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(event) => { event.preventDefault(); void handleSend(); }}
          >
            <div className="space-y-2">
              <Label htmlFor="send-to">To</Label>
              <Input
                id="send-to"
                type="email"
                value={sendTo}
                onChange={(e) => setSendTo(e.target.value)}
                placeholder="client@example.com"
              />
              {!client?.email && (
                <p className="text-xs text-slate-500">This client has no email saved. Type the address to send to.</p>
              )}
            </div>
            <div className="space-y-2">
              <Label htmlFor="send-message">Message (optional)</Label>
              <Textarea
                id="send-message"
                value={sendMessage}
                onChange={(e) => setSendMessage(e.target.value)}
                rows={3}
                placeholder="Thank you for your instructions."
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setShowSendDialog(false)}>Cancel</Button>
              <Button
                type="submit"
                disabled={busyAction === 'send' || !sendTo.trim()}
                className="bg-emerald-600 text-white hover:bg-emerald-700"
              >
                {busyAction === 'send' ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Mail className="mr-1.5 h-3.5 w-3.5" />}
                Send email
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={showVoidDialog} onOpenChange={setShowVoidDialog}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Void this invoice?</AlertDialogTitle>
            <AlertDialogDescription>This can&apos;t be undone. The invoice stays on record, marked void.</AlertDialogDescription>
          </AlertDialogHeader>
          <Textarea aria-label="Reason for voiding (optional)" value={voidReason} onChange={(e) => setVoidReason(e.target.value)} placeholder="Reason (optional)" rows={2} />
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction className="bg-red-600 hover:bg-red-700" onClick={() => void handleVoid()} disabled={busyAction === 'void'}>
              Void Invoice
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={showDeleteDialog} onOpenChange={setShowDeleteDialog}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this draft invoice?</AlertDialogTitle>
            <AlertDialogDescription>
              This draft has no lines. Deleting it removes it for good.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction className="bg-red-600 hover:bg-red-700" onClick={() => void handleDelete()} disabled={busyAction === 'delete'}>
              Delete Invoice
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={showServedDialog} onOpenChange={setShowServedDialog}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Mark as served?</AlertDialogTitle>
            <AlertDialogDescription>
              Records the date this bill of charges was served on the client. It defaults to today and can be an earlier date.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <Input type="date" aria-label="Date served" value={servedAtInput} onChange={(e) => setServedAtInput(e.target.value)} />
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => void handleMarkServed()} disabled={busyAction === 'serve'}>
              Mark Served
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
