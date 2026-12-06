import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { Link } from "react-router";
import { Money, StatusBadge } from "@/components/common";
import { Badge } from "@/components/ui/primitives";
import type { InvoiceSummary } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

export type SortKey = "invoice_date" | "due_date" | "total_amount" | "supplier_name" | "invoice_number" | "created_at" | "status";

function SortHeader({
  label,
  field,
  sort,
  order,
  onSort,
  className,
}: {
  label: string;
  field: SortKey;
  sort: SortKey;
  order: "asc" | "desc";
  onSort?: (field: SortKey) => void;
  className?: string;
}) {
  const active = sort === field;
  const Icon = !active ? ArrowUpDown : order === "asc" ? ArrowUp : ArrowDown;
  return (
    <th
      scope="col"
      className={cn("px-3 py-2.5 text-left text-xs font-semibold uppercase tracking-wide text-slate-500", className)}
      aria-sort={active ? (order === "asc" ? "ascending" : "descending") : "none"}
    >
      {onSort ? (
        <button className="inline-flex items-center gap-1 hover:text-slate-900" onClick={() => onSort(field)}>
          {label}
          <Icon className="size-3" aria-hidden />
        </button>
      ) : (
        label
      )}
    </th>
  );
}

export function InvoiceTable({
  items,
  sort = "invoice_date",
  order = "desc",
  onSort,
}: {
  items: InvoiceSummary[];
  sort?: SortKey;
  order?: "asc" | "desc";
  onSort?: (field: SortKey) => void;
}) {
  const h = { sort, order, onSort };
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50">
          <tr>
            <SortHeader label="Supplier" field="supplier_name" {...h} />
            <SortHeader label="Number" field="invoice_number" {...h} className="hidden md:table-cell" />
            <SortHeader label="Date" field="invoice_date" {...h} />
            <SortHeader label="Due" field="due_date" {...h} className="hidden sm:table-cell" />
            <SortHeader label="Total" field="total_amount" {...h} className="text-right" />
            <th scope="col" className="hidden px-3 py-2.5 text-right text-xs font-semibold uppercase tracking-wide text-slate-500 lg:table-cell">
              Outstanding
            </th>
            <SortHeader label="Status" field="status" {...h} />
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {items.map((inv) => (
            <tr key={inv.id} className="hover:bg-slate-50">
              <td className="max-w-56 px-3 py-2.5">
                <Link to={`/app/invoices/${inv.id}`} className="block truncate font-medium text-slate-900 hover:text-indigo-700">
                  {inv.supplier_name || <span className="italic text-slate-400">Unknown supplier</span>}
                </Link>
                {inv.category_name && <span className="text-xs text-slate-500">{inv.category_name}</span>}
              </td>
              <td className="hidden px-3 py-2.5 text-slate-600 md:table-cell">{inv.invoice_number || "—"}</td>
              <td className="whitespace-nowrap px-3 py-2.5 text-slate-600">{formatDate(inv.invoice_date)}</td>
              <td className="hidden whitespace-nowrap px-3 py-2.5 text-slate-600 sm:table-cell">{formatDate(inv.due_date)}</td>
              <td className="whitespace-nowrap px-3 py-2.5 text-right font-medium">
                <Money amount={inv.total_amount} currency={inv.currency} />
              </td>
              <td className="hidden whitespace-nowrap px-3 py-2.5 text-right text-slate-600 lg:table-cell">
                {inv.review_status === "confirmed" ? <Money amount={inv.outstanding} currency={inv.currency} /> : "—"}
              </td>
              <td className="whitespace-nowrap px-3 py-2.5">
                <StatusBadge status={inv.status} daysOverdue={inv.days_overdue} />
                {inv.source === "upload" && inv.review_status === "needs_review" && (
                  <Badge className="ml-1 hidden xl:inline-flex">Uploaded</Badge>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
