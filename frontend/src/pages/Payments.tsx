import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Download, Wallet } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { Money, Pagination, QueryError } from "@/components/common";
import { Button } from "@/components/ui/button";
import { EmptyState, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api, downloadFile, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle } from "@/lib/hooks";
import type { Payment } from "@/lib/types";
import { formatDate, formatMoney, humanize } from "@/lib/utils";

interface PaymentList {
  total: number;
  items: Payment[];
  totals_by_currency: { currency: string; total: string }[];
}

export default function Payments() {
  useDocumentTitle("Payments");
  const { id, path } = useWorkspace();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [method, setMethod] = useState("");
  const [page, setPage] = useState(1);
  const params = new URLSearchParams({ page: String(page), page_size: "50" });
  if (from) params.set("date_from", from);
  if (to) params.set("date_to", to);
  if (method) params.set("method", method);
  const q = useQuery({
    queryKey: ["ws", id, "payments", params.toString()],
    queryFn: () => api<PaymentList>(path(`/payments?${params.toString()}`)),
    placeholderData: keepPreviousData,
  });

  const exportCsv = async () => {
    const p = new URLSearchParams();
    if (from) p.set("date_from", from);
    if (to) p.set("date_to", to);
    try {
      await downloadFile(path(`/exports/payments.csv?${p.toString()}`), "payments.csv");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Payments"
        description="Every payment recorded against an invoice. To record a payment, open the invoice."
        actions={
          <Button variant="outline" onClick={exportCsv}>
            <Download /> Export CSV
          </Button>
        }
      />
      <div className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-3 text-sm">
        <label className="space-y-1">
          <span className="block text-xs text-slate-500">Paid from</span>
          <Input type="date" value={from} onChange={(e) => (setFrom(e.target.value), setPage(1))} />
        </label>
        <label className="space-y-1">
          <span className="block text-xs text-slate-500">Paid to</span>
          <Input type="date" value={to} onChange={(e) => (setTo(e.target.value), setPage(1))} />
        </label>
        <label className="space-y-1">
          <span className="block text-xs text-slate-500">Method</span>
          <Select value={method} onChange={(e) => (setMethod(e.target.value), setPage(1))}>
            <option value="">All methods</option>
            {["bank_transfer", "card", "direct_debit", "cash", "cheque", "other"].map((m) => (
              <option key={m} value={m}>
                {humanize(m)}
              </option>
            ))}
          </Select>
        </label>
        {q.data && q.data.totals_by_currency.length > 0 && (
          <p className="ml-auto text-slate-600">
            Total paid:{" "}
            {q.data.totals_by_currency.map((t, i) => (
              <span key={t.currency} className="font-semibold text-slate-900">
                {i > 0 && " · "}
                {formatMoney(t.total, t.currency)}
              </span>
            ))}
          </p>
        )}
      </div>
      {q.isLoading ? (
        <Skeleton className="h-80" />
      ) : q.isError ? (
        <QueryError error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data!.items.length ? (
        <EmptyState icon={<Wallet />} title="No payments found" description="Payments you record on invoices appear here." />
      ) : (
        <>
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-3 py-2.5">Paid on</th>
                  <th className="px-3 py-2.5">Supplier</th>
                  <th className="hidden px-3 py-2.5 sm:table-cell">Invoice</th>
                  <th className="px-3 py-2.5">Method</th>
                  <th className="hidden px-3 py-2.5 md:table-cell">Reference</th>
                  <th className="px-3 py-2.5 text-right">Amount</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {q.data!.items.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50">
                    <td className="whitespace-nowrap px-3 py-2.5">{formatDate(p.paid_on)}</td>
                    <td className="max-w-48 truncate px-3 py-2.5">
                      <Link to={`/app/invoices/${p.invoice_id}`} className="font-medium hover:text-indigo-700">
                        {p.supplier_name || "Unknown supplier"}
                      </Link>
                    </td>
                    <td className="hidden px-3 py-2.5 text-slate-600 sm:table-cell">{p.invoice_number || "—"}</td>
                    <td className="px-3 py-2.5 text-slate-600">{humanize(p.method)}</td>
                    <td className="hidden max-w-40 truncate px-3 py-2.5 text-slate-600 md:table-cell">{p.reference || "—"}</td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-right font-medium">
                      <Money amount={p.amount} currency={p.currency} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination page={page} pageSize={50} total={q.data!.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}
