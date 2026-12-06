import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CalendarClock, ClipboardCheck, FileText, Loader2, Plus, Upload, Wallet } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { actionLabel, Money, QueryError, StatCard, StatusBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Alert, Card, CardContent, CardHeader, CardTitle, EmptyState, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useExtractionStatus } from "@/lib/hooks";
import type { Dashboard as DashboardData, InvoiceSummary } from "@/lib/types";
import { formatCompactMoney, formatDate, formatMonth, formatMoney, timeAgo } from "@/lib/utils";

function InvoiceRows({ items, empty }: { items: InvoiceSummary[]; empty: string }) {
  if (!items.length) return <p className="py-6 text-center text-sm text-slate-500">{empty}</p>;
  return (
    <ul className="divide-y divide-slate-100">
      {items.map((inv) => (
        <li key={inv.id}>
          <Link to={`/app/invoices/${inv.id}`} className="flex items-center gap-3 py-2.5 hover:bg-slate-50">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium text-slate-900">{inv.supplier_name || "Unknown supplier"}</p>
              <p className="text-xs text-slate-500">
                {inv.invoice_number || "No number"} · due {formatDate(inv.due_date)}
              </p>
            </div>
            <div className="text-right">
              <Money amount={inv.outstanding} currency={inv.currency} className="text-sm font-medium" />
              <div className="mt-0.5">
                <StatusBadge status={inv.status} daysOverdue={inv.days_overdue} />
              </div>
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default function Dashboard() {
  useDocumentTitle("Dashboard");
  const { id, path, can, workspace } = useWorkspace();
  const extraction = useExtractionStatus();
  const q = useQuery({ queryKey: ["ws", id, "dashboard"], queryFn: () => api<DashboardData>(path("/dashboard")), refetchInterval: 60_000 });
  const [chosen, setChosen] = useState<string | null>(null);

  const actions = can("editor") && (
    <>
      <Button asChild variant="outline">
        <Link to="/app/invoices/new">
          <Plus /> Add manually
        </Link>
      </Button>
      <Button asChild>
        <Link to="/app/upload">
          <Upload /> Upload invoice
        </Link>
      </Button>
    </>
  );

  if (q.isLoading)
    return (
      <div className="space-y-4">
        <PageHeader title="Dashboard" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
        <Skeleton className="h-72" />
      </div>
    );
  if (q.isError) return <QueryError error={q.error} onRetry={() => q.refetch()} />;
  const data = q.data!;
  const currency = chosen && data.currencies.includes(chosen) ? chosen : data.primary_currency;
  const t = data.totals.find((x) => x.currency === currency);
  const empty = data.totals.length === 0;

  return (
    <div className="space-y-6">
      <PageHeader title="Dashboard" description={`${workspace.name} · today is ${formatDate(data.today)} (${workspace.timezone})`} actions={actions} />

      {extraction.data && !extraction.data.ai_enabled && (
        <Alert tone="info" title={extraction.data.mode === "disabled" ? "Automatic extraction is off" : "AI extraction is not configured"}>
          {extraction.data.message}
        </Alert>
      )}
      {data.pending_review_count > 0 && (
        <Alert tone="warning" title={`${data.pending_review_count} invoice${data.pending_review_count === 1 ? "" : "s"} waiting for review`}>
          Draft and extracted invoices are not included in totals until they are confirmed.{" "}
          <Link to="/app/review" className="font-medium underline">
            Open the review queue
          </Link>
          {data.processing_documents > 0 && (
            <span className="ml-2 inline-flex items-center gap-1">
              <Loader2 className="size-3 animate-spin" /> {data.processing_documents} document(s) still being read
            </span>
          )}
        </Alert>
      )}

      {empty ? (
        <EmptyState
          icon={<FileText />}
          title="No confirmed invoices yet"
          description="Upload an invoice or add one manually. Totals, charts and overdue alerts appear here once invoices are confirmed."
          action={actions || undefined}
        />
      ) : (
        <>
          {data.currencies.length > 1 && (
            <div className="flex items-center gap-2 text-sm">
              <label htmlFor="dash-currency" className="text-slate-600">
                Currency
              </label>
              <Select id="dash-currency" className="w-28" value={currency} onChange={(e) => setChosen(e.target.value)}>
                {data.currencies.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </Select>
              <span className="text-xs text-slate-500">Amounts in different currencies are never added together.</span>
            </div>
          )}
          {t && (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <StatCard label="Total invoiced" value={formatMoney(t.total_value, currency)} hint={`${t.invoice_count} confirmed invoices`} icon={<FileText />} />
              <StatCard label="Paid" value={formatMoney(t.paid_amount, currency)} hint={`${t.paid_count} fully paid`} icon={<Wallet />} tone="green" />
              <StatCard
                label="Outstanding"
                value={formatMoney(t.outstanding_amount, currency)}
                hint={`${t.unpaid_count} unpaid · ${t.partially_paid_count} partially paid`}
                icon={<CalendarClock />}
                tone="amber"
              />
              <StatCard
                label="Overdue"
                value={formatMoney(t.overdue_amount, currency)}
                hint={`${t.overdue_count} overdue invoices`}
                icon={<AlertTriangle />}
                tone={t.overdue_count ? "red" : undefined}
              />
            </div>
          )}
          <Card>
            <CardHeader>
              <CardTitle>Invoiced vs paid by month ({currency})</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="h-72" role="img" aria-label={`Monthly invoiced and paid amounts in ${currency}`}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.monthly} margin={{ left: 8, right: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
                    <XAxis dataKey="month" tickFormatter={formatMonth} fontSize={12} />
                    <YAxis tickFormatter={(v: number) => formatCompactMoney(v, currency)} fontSize={12} width={70} />
                    <Tooltip
                      formatter={(v) => formatCompactMoney(Number(v), currency)}
                      labelFormatter={(l) => formatMonth(String(l))}
                    />
                    <Legend />
                    <Bar dataKey={currency} name="Invoiced" fill="#6366f1" radius={[3, 3, 0, 0]} />
                    <Bar dataKey={`${currency}_paid`} name="Paid" fill="#10b981" radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </CardContent>
          </Card>
        </>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <AlertTriangle className="size-4 text-red-600" /> Overdue
            </CardTitle>
          </CardHeader>
          <CardContent>
            <InvoiceRows items={data.overdue} empty="Nothing is overdue." />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <CalendarClock className="size-4 text-amber-600" /> Due in the next 30 days
            </CardTitle>
          </CardHeader>
          <CardContent>
            <InvoiceRows items={data.upcoming} empty="No upcoming due dates." />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ClipboardCheck className="size-4 text-slate-500" /> Recent activity
            </CardTitle>
          </CardHeader>
          <CardContent>
            {data.recent_activity.length ? (
              <ul className="space-y-2.5 text-sm">
                {data.recent_activity.map((a) => (
                  <li key={a.id} className="flex justify-between gap-2">
                    <span className="min-w-0 truncate text-slate-700">
                      <span className="font-medium text-slate-900">{a.actor}</span> {actionLabel(a.action)}
                    </span>
                    <span className="shrink-0 text-xs text-slate-400">{timeAgo(a.created_at)}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="py-6 text-center text-sm text-slate-500">No activity yet.</p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
