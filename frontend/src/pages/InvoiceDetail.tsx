import { useMutation } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, CheckCircle2, CopyCheck, Loader2, RotateCcw, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import { FIELD_LABELS, Money, QueryError, StatusBadge } from "@/components/common";
import { DocumentPanel } from "@/components/DocumentPanel";
import { InvoiceForm, type InvoicePayload } from "@/components/InvoiceForm";
import { PaymentsPanel } from "@/components/PaymentsPanel";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/overlay";
import { Alert, Badge, Card, CardContent, CardHeader, CardTitle, Skeleton } from "@/components/ui/primitives";
import { api, ApiError, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useCategories, useDocumentTitle, useExtractionStatus, useInvalidateInvoices, useInvoice } from "@/lib/hooks";
import type { InvoiceDetail as Invoice, ReviewIssue } from "@/lib/types";
import { formatDate } from "@/lib/utils";

function DuplicatesCard({ invoice }: { invoice: Invoice }) {
  const { path, can } = useWorkspace();
  const invalidate = useInvalidateInvoices();
  const dismiss = useMutation({
    mutationFn: (other: string) => api(path(`/invoices/${invoice.id}/duplicates/${other}/dismiss`), { method: "POST" }),
    onSuccess: () => {
      toast.success("Marked as not a duplicate");
      invalidate();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (!invoice.possible_duplicates.length) return null;
  return (
    <Alert tone="warning" title="Possible duplicate">
      <p className="mb-2">This invoice looks similar to another one. Check before paying; nothing has been merged or deleted.</p>
      <ul className="space-y-2">
        {invoice.possible_duplicates.map((d) => (
          <li key={d.invoice_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-white/70 px-3 py-2">
            <div className="min-w-0">
              <Link to={`/app/invoices/${d.invoice_id}`} className="font-medium underline">
                {d.supplier_name || "Unknown supplier"} · {d.invoice_number || "no number"}
              </Link>
              <span className="ml-1 text-xs">
                {formatDate(d.invoice_date)} · <Money amount={d.total_amount} currency={d.currency} />
              </span>
              <p className="text-xs">
                <Badge tone={d.confidence === "high" ? "red" : "amber"} className="mr-1">
                  {d.confidence} likelihood
                </Badge>
                {d.messages.join(" ")}
              </p>
            </div>
            {can("editor") && (
              <Button size="sm" variant="outline" loading={dismiss.isPending && dismiss.variables === d.invoice_id} onClick={() => dismiss.mutate(d.invoice_id)}>
                <CopyCheck /> Not a duplicate
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Alert>
  );
}

function ConfirmWarningsDialog({
  issues,
  open,
  onOpenChange,
  onConfirm,
  loading,
}: {
  issues: ReviewIssue[];
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onConfirm: () => void;
  loading: boolean;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Confirm with warnings?" description="These values may be wrong. Compare them with the document before confirming.">
        <ul className="space-y-1.5 text-sm">
          {issues.map((i) => (
            <li key={`${i.field}-${i.kind}`} className="flex gap-2">
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" />
              <span>
                <strong>{FIELD_LABELS[i.field] ?? i.field}:</strong> {i.message}
              </span>
            </li>
          ))}
        </ul>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Go back and check
          </Button>
          <Button onClick={onConfirm} loading={loading}>
            I have checked these values
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export default function InvoiceDetail() {
  const { invoiceId } = useParams();
  const { path, can, workspace } = useWorkspace();
  const navigate = useNavigate();
  const q = useInvoice(invoiceId);
  const categories = useCategories();
  const extraction = useExtractionStatus();
  const invalidate = useInvalidateInvoices();
  const [warnings, setWarnings] = useState<ReviewIssue[] | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteDocs, setDeleteDocs] = useState(false);
  const inv = q.data;
  useDocumentTitle(inv ? `${inv.supplier_name || "Invoice"} ${inv.invoice_number || ""}`.trim() : "Invoice");

  const save = useMutation({
    mutationFn: (body: InvoicePayload) => api<Invoice>(path(`/invoices/${invoiceId}`), { method: "PATCH", body }),
    onSuccess: () => {
      toast.success("Changes saved");
      invalidate();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const confirm = useMutation({
    mutationFn: (acknowledge: boolean) => api<Invoice>(path(`/invoices/${invoiceId}/confirm`), { body: { acknowledge_warnings: acknowledge } }),
    onSuccess: () => {
      setWarnings(null);
      toast.success("Invoice confirmed");
      invalidate();
    },
    onError: (e) => {
      if (e instanceof ApiError && e.status === 409 && e.detail && typeof e.detail === "object" && "issues" in e.detail) {
        setWarnings((e.detail as { issues: ReviewIssue[] }).issues);
        return;
      }
      toast.error(errorMessage(e));
    },
  });
  const reopen = useMutation({
    mutationFn: () => api(path(`/invoices/${invoiceId}/reopen`), { method: "POST" }),
    onSuccess: () => {
      toast.success("Reopened for review");
      invalidate();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(path(`/invoices/${invoiceId}?delete_documents=${deleteDocs}`), { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Invoice deleted");
      invalidate();
      navigate("/app/invoices");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  if (q.isLoading)
    return (
      <div className="grid gap-6 lg:grid-cols-2">
        <Skeleton className="h-[70vh]" />
        <Skeleton className="h-[70vh]" />
      </div>
    );
  if (q.isError) return <QueryError error={q.error} onRetry={() => q.refetch()} />;
  if (!inv) return null;

  const reviewing = inv.review_status === "needs_review";
  const reading = inv.documents.some((d) => d.extraction_status === "queued" || d.extraction_status === "processing");
  const missing = inv.review_issues.filter((i) => i.kind === "missing");
  const threshold = extraction.data?.low_confidence_threshold ?? 0.8;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link to={reviewing ? "/app/review" : "/app/invoices"} className="mb-1 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900">
            <ArrowLeft className="size-4" /> {reviewing ? "Review queue" : "Invoices"}
          </Link>
          <h1 className="flex flex-wrap items-center gap-2 text-xl font-semibold text-slate-900 sm:text-2xl">
            {inv.supplier_name || "Unknown supplier"}
            {inv.invoice_number && <span className="text-slate-400">#{inv.invoice_number}</span>}
            <StatusBadge status={inv.status} daysOverdue={inv.days_overdue} />
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {inv.source === "upload" ? "Uploaded" : "Entered manually"} {formatDate(inv.created_at)}
            {inv.extraction_provider && ` · read by ${inv.extraction_provider}`}
            {inv.confirmed_at && ` · confirmed ${formatDate(inv.confirmed_at)}`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {reviewing && can("editor") && (
            <Button onClick={() => confirm.mutate(false)} loading={confirm.isPending && !warnings} disabled={reading || missing.length > 0}>
              <CheckCircle2 /> Confirm invoice
            </Button>
          )}
          {!reviewing && can("editor") && Number(inv.amount_paid) === 0 && (
            <Button variant="outline" onClick={() => reopen.mutate()} loading={reopen.isPending}>
              <RotateCcw /> Reopen for review
            </Button>
          )}
          {can("admin") && (
            <Button variant="outline" onClick={() => setDeleting(true)} aria-label="Delete invoice">
              <Trash2 />
            </Button>
          )}
        </div>
      </div>

      {reading && (
        <Alert tone="info">
          <span className="inline-flex items-center gap-2">
            <Loader2 className="size-4 animate-spin" /> The document is being read. Extracted values will appear here automatically.
          </span>
        </Alert>
      )}
      {reviewing && !reading && (
        <Alert tone={missing.length ? "error" : inv.review_issues.length ? "warning" : "success"} title="Review before confirming">
          {missing.length > 0
            ? `Fill in: ${missing.map((m) => FIELD_LABELS[m.field] ?? m.field).join(", ")}. `
            : inv.review_issues.length
              ? `${inv.review_issues.length} value(s) need a second look (highlighted below). `
              : "All required values are present. "}
          Compare each value with the document. Badges show where a value came from and the extractor's confidence; values you change are
          marked as edited and are never overwritten by a later extraction.
        </Alert>
      )}
      {inv.extraction_warnings.length > 0 && reviewing && (
        <Alert tone="warning" title="Notes from the extractor">
          <ul className="list-disc pl-5">
            {inv.extraction_warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </Alert>
      )}
      <DuplicatesCard invoice={inv} />

      <div className="grid gap-6 xl:grid-cols-2">
        <div className="xl:sticky xl:top-4 xl:self-start">
          <DocumentPanel documents={inv.documents} canReextract={reviewing} />
        </div>
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>{reviewing ? "Check the details" : "Invoice details"}</CardTitle>
            </CardHeader>
            <CardContent>
              <InvoiceForm
                key={inv.updated_at}
                invoice={inv}
                defaultCurrency={workspace.default_currency}
                categories={categories.data ?? []}
                issues={inv.review_issues}
                threshold={threshold}
                readOnly={!can("editor") || reading}
                lockCurrency={Number(inv.amount_paid) > 0}
                submitLabel="Save changes"
                busy={save.isPending}
                onSubmit={(body) => save.mutate(body)}
              />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Payments</CardTitle>
            </CardHeader>
            <CardContent>
              <PaymentsPanel invoice={inv} />
            </CardContent>
          </Card>
        </div>
      </div>

      <ConfirmWarningsDialog
        issues={warnings ?? []}
        open={!!warnings}
        onOpenChange={(o) => !o && setWarnings(null)}
        onConfirm={() => confirm.mutate(true)}
        loading={confirm.isPending}
      />
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title="Delete this invoice?"
        description="The invoice, its line items and its payments are permanently deleted. This cannot be undone."
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
      >
        {inv.documents.length > 0 && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={deleteDocs} onChange={(e) => setDeleteDocs(e.target.checked)} />
            Also delete the {inv.documents.length} attached document(s). Otherwise they stay in the document library.
          </label>
        )}
      </ConfirmDialog>
    </div>
  );
}
