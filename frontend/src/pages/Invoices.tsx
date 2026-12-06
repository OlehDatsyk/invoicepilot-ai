import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Download, FileText, Plus, Search, Upload, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { Pagination, QueryError } from "@/components/common";
import { InvoiceTable, type SortKey } from "@/components/InvoiceTable";
import { Button } from "@/components/ui/button";
import { EmptyState, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api, downloadFile, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useCategories, useDebounced, useDocumentTitle } from "@/lib/hooks";
import type { InvoiceList } from "@/lib/types";
import { CURRENCIES, formatMoney } from "@/lib/utils";

const STATUSES = [
  ["", "All statuses"],
  ["pending_review", "Needs review"],
  ["confirmed", "Confirmed"],
  ["outstanding", "Outstanding (unpaid + partial)"],
  ["unpaid", "Unpaid (not overdue)"],
  ["partially_paid", "Partially paid (not overdue)"],
  ["overdue", "Overdue"],
  ["paid", "Paid"],
] as const;

const FILTER_KEYS = ["q", "status", "currency", "category_id", "date_from", "date_to", "min_amount", "max_amount", "source"] as const;

export default function Invoices() {
  useDocumentTitle("Invoices");
  const { id, path, can } = useWorkspace();
  const categories = useCategories();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const debouncedQ = useDebounced(q);
  const sort = (params.get("sort") as SortKey) || "invoice_date";
  const order = (params.get("order") as "asc" | "desc") || "desc";
  const page = Number(params.get("page") || 1);
  const [exporting, setExporting] = useState(false);

  const query = useMemo(() => {
    const s = new URLSearchParams();
    for (const k of FILTER_KEYS) {
      const v = k === "q" ? debouncedQ.trim() : params.get(k);
      if (v) s.set(k === "category_id" && v === "none" ? "uncategorised" : k, k === "category_id" && v === "none" ? "true" : v);
    }
    return s;
  }, [params, debouncedQ]);

  const listQuery = new URLSearchParams(query);
  listQuery.set("sort", sort);
  listQuery.set("order", order);
  listQuery.set("page", String(page));
  listQuery.set("page_size", "25");

  const list = useQuery({
    queryKey: ["ws", id, "invoices", listQuery.toString()],
    queryFn: () => api<InvoiceList>(path(`/invoices?${listQuery.toString()}`)),
    placeholderData: keepPreviousData,
  });

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };
  const onSort = (field: SortKey) => {
    const next = new URLSearchParams(params);
    next.set("sort", field);
    next.set("order", sort === field && order === "desc" ? "asc" : "desc");
    setParams(next, { replace: true });
  };
  const hasFilters = FILTER_KEYS.some((k) => params.get(k)) || !!q;

  const exportCsv = async () => {
    setExporting(true);
    try {
      await downloadFile(path(`/exports/invoices.csv?${query.toString()}`), "invoices.csv");
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Invoices"
        description="Search, filter and sort every invoice in this workspace."
        actions={
          <>
            <Button variant="outline" onClick={exportCsv} loading={exporting}>
              <Download /> Export CSV
            </Button>
            {can("editor") && (
              <>
                <Button asChild variant="outline">
                  <Link to="/app/invoices/new">
                    <Plus /> Add manually
                  </Link>
                </Button>
                <Button asChild>
                  <Link to="/app/upload">
                    <Upload /> Upload
                  </Link>
                </Button>
              </>
            )}
          </>
        }
      />

      <div className="grid gap-2 rounded-xl border border-slate-200 bg-white p-3 sm:grid-cols-2 lg:grid-cols-6">
        <div className="relative sm:col-span-2">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-slate-400" aria-hidden />
          <Input
            aria-label="Search invoices"
            placeholder="Search supplier, number, notes…"
            className="pl-8"
            value={q}
            maxLength={200}
            onChange={(e) => {
              setQ(e.target.value);
              set("q", e.target.value);
            }}
          />
        </div>
        <Select aria-label="Status" value={params.get("status") ?? ""} onChange={(e) => set("status", e.target.value)}>
          {STATUSES.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </Select>
        <Select aria-label="Currency" value={params.get("currency") ?? ""} onChange={(e) => set("currency", e.target.value)}>
          <option value="">All currencies</option>
          {CURRENCIES.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </Select>
        <Select aria-label="Category" value={params.get("category_id") ?? ""} onChange={(e) => set("category_id", e.target.value)}>
          <option value="">All categories</option>
          <option value="none">Uncategorised</option>
          {categories.data?.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
        <Select aria-label="Source" value={params.get("source") ?? ""} onChange={(e) => set("source", e.target.value)}>
          <option value="">Any source</option>
          <option value="upload">Uploaded</option>
          <option value="manual">Entered manually</option>
        </Select>
        <label className="flex items-center gap-2 text-xs text-slate-500">
          From
          <Input type="date" aria-label="Invoice date from" value={params.get("date_from") ?? ""} onChange={(e) => set("date_from", e.target.value)} />
        </label>
        <label className="flex items-center gap-2 text-xs text-slate-500">
          To
          <Input type="date" aria-label="Invoice date to" value={params.get("date_to") ?? ""} onChange={(e) => set("date_to", e.target.value)} />
        </label>
        <Input
          aria-label="Minimum total"
          placeholder="Min total"
          inputMode="decimal"
          value={params.get("min_amount") ?? ""}
          onChange={(e) => set("min_amount", e.target.value.replace(/[^0-9.]/g, ""))}
        />
        <Input
          aria-label="Maximum total"
          placeholder="Max total"
          inputMode="decimal"
          value={params.get("max_amount") ?? ""}
          onChange={(e) => set("max_amount", e.target.value.replace(/[^0-9.]/g, ""))}
        />
        {hasFilters && (
          <Button
            variant="ghost"
            className="sm:col-span-2"
            onClick={() => {
              setQ("");
              setParams(new URLSearchParams(), { replace: true });
            }}
          >
            <X /> Clear filters
          </Button>
        )}
      </div>

      {list.data && list.data.totals_by_currency.length > 0 && (
        <div className="flex flex-wrap gap-2 text-sm" aria-label="Totals for confirmed invoices matching the filters">
          {list.data.totals_by_currency.map((t) => (
            <span key={t.currency} className="rounded-lg border border-slate-200 bg-white px-3 py-1.5">
              <span className="font-medium">{formatMoney(t.total, t.currency)}</span>
              <span className="text-slate-500"> total · {formatMoney(t.outstanding, t.currency)} outstanding · {t.count} confirmed</span>
            </span>
          ))}
        </div>
      )}

      {list.isLoading ? (
        <Skeleton className="h-96" />
      ) : list.isError ? (
        <QueryError error={list.error} onRetry={() => list.refetch()} />
      ) : list.data!.items.length === 0 ? (
        <EmptyState
          icon={<FileText />}
          title={hasFilters ? "No invoices match these filters" : "No invoices yet"}
          description={hasFilters ? "Try removing a filter." : "Upload an invoice or add one manually to get started."}
        />
      ) : (
        <>
          <InvoiceTable items={list.data!.items} sort={sort} order={order} onSort={onSort} />
          <Pagination page={page} pageSize={25} total={list.data!.total} onPage={(p) => set("page", String(p))} />
        </>
      )}
    </div>
  );
}
