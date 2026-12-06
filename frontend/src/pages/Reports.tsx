import { FileSpreadsheet, FileText, Wallet } from "lucide-react";
import { type ReactNode, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { downloadFile, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle } from "@/lib/hooks";
import { CURRENCIES } from "@/lib/utils";

function ExportCard({ icon, title, description, children, onExport }: { icon: ReactNode; title: string; description: string; children?: ReactNode; onExport: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <span className="text-indigo-600 [&_svg]:size-5">{icon}</span>
          {title}
        </CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {children}
        <Button
          loading={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await onExport();
            } catch (e) {
              toast.error(errorMessage(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          Download
        </Button>
      </CardContent>
    </Card>
  );
}

export default function Reports() {
  useDocumentTitle("Reports & exports");
  const { path, workspace } = useWorkspace();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [currency, setCurrency] = useState(workspace.default_currency);
  const [status, setStatus] = useState("");
  const [drafts, setDrafts] = useState(false);

  const range = () => {
    const p = new URLSearchParams();
    if (from) p.set("date_from", from);
    if (to) p.set("date_to", to);
    return p;
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports & exports"
        description="Exports contain this workspace's data only and are recorded in the activity log. CSV cells that could run as spreadsheet formulas are escaped."
      />
      <div className="grid gap-4 rounded-xl border border-slate-200 bg-white p-4 sm:grid-cols-3">
        <Field label="From (invoice / payment date)" htmlFor="r-from">
          <Input id="r-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="To" htmlFor="r-to">
          <Input id="r-to" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </Field>
        <p className="self-end text-xs text-slate-500">Leave empty for everything (CSV) or the last 12 months (PDF report).</p>
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <ExportCard
          icon={<FileSpreadsheet />}
          title="Invoices (CSV)"
          description="One row per invoice with amounts, status, outstanding balance and category. Opens in Excel, Numbers or Google Sheets."
          onExport={() => {
            const p = range();
            if (status) p.set("status", status);
            if (drafts) p.set("include_drafts", "true");
            return downloadFile(path(`/exports/invoices.csv?${p.toString()}`), "invoices.csv");
          }}
        >
          <Field label="Status" htmlFor="r-status">
            <Select id="r-status" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All confirmed</option>
              <option value="outstanding">Outstanding</option>
              <option value="overdue">Overdue</option>
              <option value="paid">Paid</option>
            </Select>
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={drafts} onChange={(e) => setDrafts(e.target.checked)} /> Include unconfirmed drafts
          </label>
        </ExportCard>
        <ExportCard
          icon={<Wallet />}
          title="Payments (CSV)"
          description="Every recorded payment with date, method, reference and the invoice it belongs to."
          onExport={() => downloadFile(path(`/exports/payments.csv?${range().toString()}`), "payments.csv")}
        />
        <ExportCard
          icon={<FileText />}
          title="Summary report (PDF)"
          description="Totals, monthly figures, top suppliers, categories, tax and the list of confirmed invoices for one currency."
          onExport={() => {
            const p = range();
            p.set("currency", currency);
            return downloadFile(path(`/exports/report.pdf?${p.toString()}`), "invoice-report.pdf");
          }}
        >
          <Field label="Currency" htmlFor="r-currency">
            <Select id="r-currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
              {[...new Set([workspace.default_currency, ...CURRENCIES])].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          </Field>
        </ExportCard>
      </div>
    </div>
  );
}
