import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BarChart3 } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { QueryError, StatCard } from "@/components/common";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle } from "@/lib/hooks";
import type { Analytics as AnalyticsData } from "@/lib/types";
import { formatCompactMoney, formatMonth, formatMoney } from "@/lib/utils";

const PALETTE = ["#6366f1", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#14b8a6", "#f97316", "#64748b", "#ec4899"];

// Chart geometry uses numbers; every figure shown as text comes from the exact decimal strings.
const num = (s: string | null | undefined) => (s ? Number(s) : 0);

export default function Analytics() {
  useDocumentTitle("Analytics");
  const { id, path, workspace } = useWorkspace();
  const [currency, setCurrency] = useState<string>("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const params = new URLSearchParams();
  if (currency) params.set("currency", currency);
  if (from) params.set("date_from", from);
  if (to) params.set("date_to", to);
  const q = useQuery({
    queryKey: ["ws", id, "analytics", params.toString()],
    queryFn: () => api<AnalyticsData>(path(`/analytics?${params.toString()}`)),
    placeholderData: keepPreviousData,
  });

  const header = (
    <PageHeader
      title="Analytics"
      description="Calculated from confirmed invoices only, by invoice date. Each currency is reported separately; nothing is converted."
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Select aria-label="Currency" className="w-28" value={q.data?.currency ?? currency} onChange={(e) => setCurrency(e.target.value)}>
            {(q.data?.available_currencies.length ? q.data.available_currencies : [workspace.default_currency]).map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
          <Input type="date" aria-label="From" className="w-40" value={from} onChange={(e) => setFrom(e.target.value)} />
          <Input type="date" aria-label="To" className="w-40" value={to} onChange={(e) => setTo(e.target.value)} />
        </div>
      }
    />
  );

  if (q.isLoading)
    return (
      <div>
        {header}
        <Skeleton className="h-96" />
      </div>
    );
  if (q.isError)
    return (
      <div>
        {header}
        <QueryError error={q.error} onRetry={() => q.refetch()} />
      </div>
    );
  const d = q.data!;
  const cur = d.currency;
  const money = (v: number) => formatCompactMoney(v, cur);
  const monthly = d.monthly.map((m) => ({ ...m, total_n: num(m.total), paid_n: num(m.paid), tax_n: num(m.tax) }));
  const hasData = d.monthly.some((m) => m.invoice_count > 0);

  return (
    <div className="space-y-6">
      {header}
      <p className="text-sm text-slate-500">
        {d.date_from} to {d.date_to}
      </p>
      {!hasData ? (
        <EmptyState icon={<BarChart3 />} title={`No confirmed ${cur} invoices in this period`} description="Try another date range or currency." />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Total (gross)" value={formatMoney(d.tax.gross_total, cur)} hint={`${d.summary?.invoice_count ?? 0} invoices`} />
            <StatCard label="Paid" value={formatMoney(d.paid_vs_unpaid.paid, cur)} tone="green" />
            <StatCard label="Outstanding, not yet due" value={formatMoney(d.paid_vs_unpaid.outstanding_not_overdue, cur)} tone="amber" />
            <StatCard label="Overdue" value={formatMoney(d.paid_vs_unpaid.overdue, cur)} tone={num(d.paid_vs_unpaid.overdue) > 0 ? "red" : undefined} />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Monthly expenses and payments</CardTitle>
              <CardDescription>Invoiced = gross total by invoice month. Paid = payments by payment date.</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="h-72" role="img" aria-label={`Monthly expenses and payments in ${cur}`}>
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={monthly}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
                    <XAxis dataKey="month" tickFormatter={formatMonth} fontSize={12} />
                    <YAxis tickFormatter={money} fontSize={12} width={70} />
                    <Tooltip formatter={(v) => money(Number(v))} labelFormatter={(l) => formatMonth(String(l))} />
                    <Legend />
                    <Line type="monotone" dataKey="total_n" name="Invoiced" stroke="#6366f1" strokeWidth={2} dot={false} />
                    <Line type="monotone" dataKey="paid_n" name="Paid" stroke="#10b981" strokeWidth={2} dot={false} />
                    <Line type="monotone" dataKey="tax_n" name="Tax" stroke="#f59e0b" strokeWidth={2} dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </CardContent>
          </Card>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Top suppliers</CardTitle>
              </CardHeader>
              <CardContent>
                <div style={{ height: Math.max(160, d.by_supplier.length * 32) }} role="img" aria-label="Spend by supplier">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={d.by_supplier.map((s) => ({ ...s, v: num(s.total) }))} layout="vertical" margin={{ left: 8 }}>
                      <XAxis type="number" tickFormatter={money} fontSize={12} />
                      <YAxis type="category" dataKey="name" width={140} fontSize={12} tickFormatter={(s: string) => (s.length > 20 ? `${s.slice(0, 19)}…` : s)} />
                      <Tooltip formatter={(_v, _n, item) => formatMoney(item.payload.total, cur)} />
                      <Bar dataKey="v" name="Total" fill="#6366f1" radius={[0, 3, 3, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>By category</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="h-64" role="img" aria-label="Spend by category">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie data={d.by_category.map((c) => ({ ...c, v: num(c.total) }))} dataKey="v" nameKey="name" innerRadius={50} outerRadius={90}>
                        {d.by_category.map((c, i) => (
                          <Cell key={c.name} fill={c.color || PALETTE[i % PALETTE.length]} />
                        ))}
                      </Pie>
                      <Tooltip formatter={(_v, _n, item) => formatMoney(item.payload.total, cur)} />
                      <Legend />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Tax summary</CardTitle>
              <CardDescription>
                Effective rate = tax ÷ net per invoice, grouped. It is an estimate from invoice totals, not a VAT return.
                {d.tax.invoices_without_tax_amount > 0 && ` ${d.tax.invoices_without_tax_amount} invoice(s) have no tax amount and are excluded from the rates.`}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Effective rate</th>
                      <th className="py-2 pr-4">Invoices</th>
                      <th className="py-2 pr-4 text-right">Net</th>
                      <th className="py-2 text-right">Tax</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {d.tax.by_effective_rate.map((r) => (
                      <tr key={r.rate}>
                        <td className="py-2 pr-4">{r.rate}%</td>
                        <td className="py-2 pr-4">{r.invoice_count}</td>
                        <td className="py-2 pr-4 text-right tabular-nums">{formatMoney(r.net, cur)}</td>
                        <td className="py-2 text-right tabular-nums">{formatMoney(r.tax, cur)}</td>
                      </tr>
                    ))}
                    <tr className="font-semibold">
                      <td className="py-2 pr-4">Total</td>
                      <td />
                      <td className="py-2 pr-4 text-right tabular-nums">{formatMoney(d.tax.net_total, cur)}</td>
                      <td className="py-2 text-right tabular-nums">{formatMoney(d.tax.tax_total, cur)}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
