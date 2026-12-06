import { useMutation } from "@tanstack/react-query";
import { CheckCheck, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import { Money } from "@/components/common";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/overlay";
import { Field, Input, Select, Textarea } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useInvalidateInvoices } from "@/lib/hooks";
import type { InvoiceDetail, Payment } from "@/lib/types";
import { formatDate, humanize, moneyInputError, todayISO } from "@/lib/utils";

const METHODS = ["bank_transfer", "card", "direct_debit", "cash", "cheque", "other"];

function RecordPaymentDialog({ invoice, open, onOpenChange }: { invoice: InvoiceDetail; open: boolean; onOpenChange: (o: boolean) => void }) {
  const { path } = useWorkspace();
  const invalidate = useInvalidateInvoices();
  const [amount, setAmount] = useState(invoice.outstanding ?? "");
  const [paidOn, setPaidOn] = useState(todayISO());
  const [method, setMethod] = useState("bank_transfer");
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const error = moneyInputError(amount, invoice.currency);
  const save = useMutation({
    mutationFn: () =>
      api(path(`/invoices/${invoice.id}/payments`), { body: { amount: amount.trim(), paid_on: paidOn, method, reference, notes } }),
    onSuccess: () => {
      toast.success("Payment recorded");
      invalidate();
      onOpenChange(false);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!error && amount.trim()) save.mutate();
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Record a payment" description={`Outstanding balance: ${invoice.outstanding} ${invoice.currency}. Partial payments are allowed.`}>
        <form onSubmit={submit} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={`Amount (${invoice.currency})`} htmlFor="pay-amount" error={amount ? error : null}>
              <Input id="pay-amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} required autoFocus />
            </Field>
            <Field label="Paid on" htmlFor="pay-date">
              <Input id="pay-date" type="date" value={paidOn} max={todayISO()} onChange={(e) => setPaidOn(e.target.value)} required />
            </Field>
            <Field label="Method" htmlFor="pay-method">
              <Select id="pay-method" value={method} onChange={(e) => setMethod(e.target.value)}>
                {METHODS.map((m) => (
                  <option key={m} value={m}>
                    {humanize(m)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Reference" htmlFor="pay-ref">
              <Input id="pay-ref" value={reference} maxLength={140} onChange={(e) => setReference(e.target.value)} />
            </Field>
          </div>
          <Field label="Notes" htmlFor="pay-notes">
            <Textarea id="pay-notes" value={notes} maxLength={2000} rows={2} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <div className="flex justify-end">
            <Button type="submit" loading={save.isPending} disabled={!!error || !amount.trim() || !paidOn}>
              Record payment
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function PaymentsPanel({ invoice }: { invoice: InvoiceDetail }) {
  const { path, can } = useWorkspace();
  const invalidate = useInvalidateInvoices();
  const [recording, setRecording] = useState(false);
  const [deleting, setDeleting] = useState<Payment | null>(null);
  const confirmed = invoice.review_status === "confirmed";
  const payable = confirmed && invoice.total_amount !== null && Number(invoice.total_amount) > 0 && invoice.payment_status !== "paid";

  const markPaid = useMutation({
    mutationFn: () => api(path(`/invoices/${invoice.id}/mark-paid`), { body: {} }),
    onSuccess: () => {
      toast.success("Marked as paid");
      invalidate();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (p: Payment) => api(path(`/invoices/${invoice.id}/payments/${p.id}`), { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Payment removed");
      setDeleting(null);
      invalidate();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  return (
    <div className="space-y-3">
      <dl className="grid grid-cols-3 gap-2 text-sm">
        <div className="rounded-lg bg-slate-50 p-3">
          <dt className="text-xs text-slate-500">Total</dt>
          <dd className="font-semibold">
            <Money amount={invoice.total_amount} currency={invoice.currency} />
          </dd>
        </div>
        <div className="rounded-lg bg-emerald-50 p-3">
          <dt className="text-xs text-emerald-700">Paid</dt>
          <dd className="font-semibold text-emerald-800">
            <Money amount={invoice.amount_paid} currency={invoice.currency} />
          </dd>
        </div>
        <div className="rounded-lg bg-amber-50 p-3">
          <dt className="text-xs text-amber-700">Outstanding</dt>
          <dd className="font-semibold text-amber-900">
            <Money amount={invoice.outstanding} currency={invoice.currency} />
          </dd>
        </div>
      </dl>
      {!confirmed && <p className="text-sm text-slate-500">Confirm the invoice before recording payments.</p>}
      {invoice.payments.length > 0 ? (
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
          {invoice.payments.map((p) => (
            <li key={p.id} className="flex items-center gap-3 px-3 py-2 text-sm">
              <div className="min-w-0 flex-1">
                <p className="font-medium">
                  <Money amount={p.amount} currency={p.currency} />{" "}
                  <span className="font-normal text-slate-500">
                    · {humanize(p.method)} · {formatDate(p.paid_on)}
                  </span>
                </p>
                {(p.reference || p.notes) && <p className="truncate text-xs text-slate-500">{[p.reference, p.notes].filter(Boolean).join(" · ")}</p>}
              </div>
              {can("admin") && (
                <Button size="icon" variant="ghost" aria-label="Remove payment" onClick={() => setDeleting(p)}>
                  <Trash2 />
                </Button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        confirmed && <p className="text-sm text-slate-500">No payments recorded yet.</p>
      )}
      {payable && can("editor") && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => setRecording(true)}>
            <Plus /> Record payment
          </Button>
          <Button size="sm" variant="outline" loading={markPaid.isPending} onClick={() => markPaid.mutate()}>
            <CheckCheck /> Mark fully paid today
          </Button>
        </div>
      )}
      {recording && <RecordPaymentDialog invoice={invoice} open={recording} onOpenChange={setRecording} />}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title="Remove this payment?"
        description="The invoice balance and status are recalculated. This is recorded in the activity log."
        confirmLabel="Remove payment"
        onConfirm={() => deleting && remove.mutate(deleting)}
        loading={remove.isPending}
      />
    </div>
  );
}
