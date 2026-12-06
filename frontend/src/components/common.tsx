import {
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
  Clock,
  FileQuestion,
  Loader2,
  PencilLine,
  RefreshCw,
  Sparkles,
  XCircle,
} from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Alert, Badge } from "@/components/ui/primitives";
import { errorMessage } from "@/lib/api";
import type { DocumentInfo, FieldSource, InvoiceStatus } from "@/lib/types";
import { cn, formatMoney } from "@/lib/utils";

type Tone = "neutral" | "indigo" | "green" | "amber" | "red" | "blue";

const STATUS: Record<InvoiceStatus, { tone: Tone; icon: ReactNode; label: string }> = {
  pending_review: { tone: "amber", icon: <FileQuestion />, label: "Needs review" },
  unpaid: { tone: "neutral", icon: <CircleDashed />, label: "Unpaid" },
  partially_paid: { tone: "blue", icon: <Clock />, label: "Partially paid" },
  paid: { tone: "green", icon: <CheckCircle2 />, label: "Paid" },
  overdue: { tone: "red", icon: <AlertTriangle />, label: "Overdue" },
};

export function StatusBadge({ status, daysOverdue, className }: { status: InvoiceStatus; daysOverdue?: number | null; className?: string }) {
  const s = STATUS[status] ?? { tone: "neutral" as const, icon: null, label: status };
  return (
    <Badge tone={s.tone} className={className}>
      {s.icon}
      {s.label}
      {status === "overdue" && daysOverdue ? <span className="font-normal">· {daysOverdue}d</span> : null}
    </Badge>
  );
}

const EXTRACTION: Record<DocumentInfo["extraction_status"], { tone: Tone; icon: ReactNode; label: string }> = {
  not_requested: { tone: "neutral", icon: <PencilLine />, label: "Manual entry" },
  queued: { tone: "blue", icon: <Clock />, label: "Queued" },
  processing: { tone: "blue", icon: <Loader2 className="animate-spin" />, label: "Reading…" },
  completed: { tone: "green", icon: <Sparkles />, label: "Extracted" },
  failed: { tone: "red", icon: <XCircle />, label: "Extraction failed" },
  unavailable: { tone: "neutral", icon: <PencilLine />, label: "Manual entry" },
};

export function ExtractionBadge({ status }: { status: DocumentInfo["extraction_status"] }) {
  const s = EXTRACTION[status];
  return (
    <Badge tone={s.tone}>
      {s.icon}
      {s.label}
    </Badge>
  );
}

/** Shows where a value came from and how sure the extractor was. */
export function SourceBadge({ source, confidence, threshold = 0.8 }: { source?: FieldSource; confidence?: number | null; threshold?: number }) {
  if (!source) return null;
  if (source === "manual") return <Badge>Typed</Badge>;
  if (source === "edited") return <Badge tone="indigo">Edited</Badge>;
  if (source === "default") return <Badge tone="amber">Workspace default</Badge>;
  const pct = confidence === null || confidence === undefined ? null : Math.round(confidence * 100);
  const low = pct === null || confidence! < threshold;
  return (
    <Badge tone={low ? "amber" : "green"} title="Extracted from the document. Confidence is the extractor's own estimate.">
      <Sparkles />
      {pct === null ? "Extracted" : `${pct}%`}
    </Badge>
  );
}

export function Money({ amount, currency, className }: { amount: string | null | undefined; currency: string; className?: string }) {
  return <span className={cn("tabular-nums", className)}>{formatMoney(amount, currency)}</span>;
}

export function QueryError({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <Alert tone="error" title="Could not load data">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>{errorMessage(error)}</span>
        {onRetry && (
          <Button size="sm" variant="outline" onClick={onRetry}>
            <RefreshCw /> Retry
          </Button>
        )}
      </div>
    </Alert>
  );
}

export function StatCard({
  label,
  value,
  hint,
  icon,
  tone,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  icon?: ReactNode;
  tone?: "red" | "amber" | "green";
}) {
  const toneClass = tone === "red" ? "text-red-700" : tone === "amber" ? "text-amber-700" : tone === "green" ? "text-emerald-700" : "text-slate-900";
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex items-center justify-between text-sm text-slate-500">
        <span>{label}</span>
        {icon && <span className="text-slate-400 [&_svg]:size-4">{icon}</span>}
      </div>
      <div className={cn("mt-2 text-2xl font-semibold tabular-nums", toneClass)}>{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return (
    <div className="flex items-center justify-between gap-2 px-1 py-3 text-sm text-slate-600">
      <span>
        Page {page} of {pages} · {total} total
      </span>
      <div className="flex gap-2">
        <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          Previous
        </Button>
        <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          Next
        </Button>
      </div>
    </div>
  );
}

export function actionLabel(action: string): string {
  const labels: Record<string, string> = {
    "invoice.created": "added an invoice",
    "invoice.updated": "edited an invoice",
    "invoice.confirmed": "confirmed an invoice",
    "invoice.reopened": "reopened an invoice for review",
    "invoice.deleted": "deleted an invoice",
    "invoice.extracted": "read a document automatically",
    "invoice.duplicate_dismissed": "dismissed a duplicate warning",
    "payment.recorded": "recorded a payment",
    "payment.deleted": "removed a payment",
    "document.uploaded": "uploaded a document",
    "document.deleted": "deleted a document",
    "document.attached": "moved a document",
    "document.extraction_requested": "re-ran extraction",
    "export.invoices_csv": "exported invoices (CSV)",
    "export.payments_csv": "exported payments (CSV)",
    "export.report_pdf": "exported a PDF report",
    "member.added": "added a member",
    "member.role_changed": "changed a member's role",
    "member.removed": "removed a member",
    "category.created": "added a category",
    "category.updated": "renamed a category",
    "category.deleted": "deleted a category",
    "workspace.created": "created the workspace",
    "workspace.updated": "updated workspace settings",
    "workspace.ownership_transferred": "transferred ownership",
    "user.registered": "created an account",
  };
  return labels[action] ?? action.replace(/[._]/g, " ");
}

export const FIELD_LABELS: Record<string, string> = {
  invoice_number: "Invoice number",
  supplier_name: "Supplier",
  supplier_email: "Supplier email",
  supplier_phone: "Supplier phone",
  supplier_address: "Supplier address",
  supplier_tax_id: "Supplier VAT / tax ID",
  invoice_date: "Invoice date",
  due_date: "Due date",
  currency: "Currency",
  subtotal: "Subtotal (net)",
  tax_amount: "Tax / VAT",
  total_amount: "Total",
  payment_reference: "Payment reference",
  line_items: "Line items",
};
