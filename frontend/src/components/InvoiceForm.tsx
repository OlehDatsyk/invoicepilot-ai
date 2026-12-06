import { Plus, Trash2 } from "lucide-react";
import { type FormEvent, type ReactNode, useMemo, useState } from "react";
import { FIELD_LABELS, SourceBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Alert, Field, Input, Select, Textarea } from "@/components/ui/primitives";
import type { Category, FieldSource, InvoiceDetail, LineItem, ReviewIssue } from "@/lib/types";
import { addDecimals, CURRENCIES, moneyInputError, sameDecimal } from "@/lib/utils";

const TEXT_FIELDS = [
  "invoice_number",
  "supplier_name",
  "supplier_email",
  "supplier_phone",
  "supplier_tax_id",
  "supplier_address",
  "invoice_date",
  "due_date",
  "currency",
  "subtotal",
  "tax_amount",
  "total_amount",
  "payment_reference",
  "description",
  "notes",
  "category_id",
] as const;
type FieldName = (typeof TEXT_FIELDS)[number];
export type FormValues = Record<FieldName, string>;

interface LineRow {
  key: string;
  description: string;
  quantity: string;
  unit_price: string;
  tax_rate: string;
  amount: string;
}

function toRows(items: LineItem[]): LineRow[] {
  return items.map((li, i) => ({
    key: li.id ?? `row-${i}`,
    description: li.description ?? "",
    quantity: li.quantity ?? "",
    unit_price: li.unit_price ?? "",
    tax_rate: li.tax_rate ?? "",
    amount: li.amount ?? "",
  }));
}

export function initialValues(invoice: Partial<InvoiceDetail> | null, defaultCurrency: string): FormValues {
  const v = {} as FormValues;
  for (const f of TEXT_FIELDS) {
    const raw = invoice?.[f as keyof InvoiceDetail];
    v[f] = typeof raw === "string" ? raw : "";
  }
  if (!v.currency) v.currency = defaultCurrency;
  return v;
}

const nullable = (s: string) => (s.trim() === "" ? null : s.trim());

export interface InvoicePayload {
  [key: string]: unknown;
}

/**
 * Manual entry and review form. ``onSubmit`` receives only the fields that changed (all fields when
 * creating), so editing one value never marks untouched extracted values as edited.
 */
export function InvoiceForm({
  invoice,
  defaultCurrency,
  categories,
  issues = [],
  threshold = 0.8,
  readOnly = false,
  lockCurrency = false,
  submitLabel,
  extraActions,
  onSubmit,
  busy,
}: {
  invoice: InvoiceDetail | null;
  defaultCurrency: string;
  categories: Category[];
  issues?: ReviewIssue[];
  threshold?: number;
  readOnly?: boolean;
  lockCurrency?: boolean;
  submitLabel: string;
  extraActions?: (values: { dirty: boolean; payload: () => InvoicePayload | null }) => ReactNode;
  onSubmit: (payload: InvoicePayload) => void;
  busy?: boolean;
}) {
  const start = useMemo(() => initialValues(invoice, defaultCurrency), [invoice, defaultCurrency]);
  const startRows = useMemo(() => toRows(invoice?.line_items ?? []), [invoice]);
  const [values, setValues] = useState<FormValues>(start);
  const [rows, setRows] = useState<LineRow[]>(startRows);
  const [submitted, setSubmitted] = useState(false);
  const creating = invoice === null;

  const set = (name: FieldName, value: string) => setValues((v) => ({ ...v, [name]: value }));
  const currency = values.currency || defaultCurrency;
  const sources: Record<string, FieldSource> = invoice?.field_sources ?? {};
  const confidence = invoice?.field_confidence ?? {};
  const issueFor = (field: string) => issues.find((i) => i.field === field);

  const errors: Partial<Record<FieldName | "line_items", string>> = {};
  for (const f of ["subtotal", "tax_amount", "total_amount"] as const) {
    const e = moneyInputError(values[f], currency, { allowNegative: true });
    if (e) errors[f] = e;
  }
  if (values.supplier_email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(values.supplier_email)) errors.supplier_email = "Not a valid email address";
  if (values.invoice_date && values.due_date && values.due_date < values.invoice_date) errors.due_date = "Due date is before the invoice date";
  rows.forEach((r, i) => {
    const e = moneyInputError(r.amount, currency, { allowNegative: true });
    if (e) errors.line_items = `Line ${i + 1}: ${e}`;
    for (const [label, val] of [
      ["quantity", r.quantity],
      ["unit price", r.unit_price],
      ["tax rate", r.tax_rate],
    ] as const) {
      if (val && !/^-?\d+(\.\d{1,4})?$/.test(val.trim())) errors.line_items = `Line ${i + 1}: ${label} must be a number`;
    }
  });
  const blockingErrors = Object.entries(errors).filter(([k]) => k !== "due_date" || !creating);

  const rowsChanged = JSON.stringify(rows.map(({ key: _k, ...r }) => r)) !== JSON.stringify(startRows.map(({ key: _k, ...r }) => r));
  const changedFields = TEXT_FIELDS.filter((f) => values[f] !== start[f]);
  const dirty = changedFields.length > 0 || rowsChanged;

  const buildPayload = (): InvoicePayload | null => {
    if (Object.keys(errors).length) return null;
    const body: InvoicePayload = {};
    for (const f of creating ? TEXT_FIELDS : changedFields) {
      if (f === "description" || f === "notes") body[f] = values[f];
      else body[f] = nullable(values[f]);
    }
    if (creating || rowsChanged) {
      body.line_items = rows
        .filter((r) => r.description.trim() || r.amount.trim())
        .map((r) => ({
          description: r.description.trim(),
          quantity: nullable(r.quantity),
          unit_price: nullable(r.unit_price),
          tax_rate: nullable(r.tax_rate),
          amount: nullable(r.amount),
        }));
    }
    return body;
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    const payload = buildPayload();
    if (payload) onSubmit(payload);
  };

  const sum = values.subtotal && values.tax_amount ? addDecimals(values.subtotal, values.tax_amount) : null;
  const totalsMismatch = sum !== null && values.total_amount !== "" && !sameDecimal(sum, values.total_amount);

  const badge = (f: string) => (!creating ? <SourceBadge source={sources[f]} confidence={confidence[f]} threshold={threshold} /> : null);
  const block = (f: FieldName, control: ReactNode, className?: string, note?: ReactNode) => {
    const issue = issueFor(f);
    const error = submitted || values[f] ? errors[f] : null;
    return (
      <div key={f} className={className ? `space-y-1.5 ${className}` : "space-y-1.5"}>
        <label htmlFor={`f-${f}`} className="flex flex-wrap items-center gap-1.5 text-sm font-medium text-slate-700">
          {FIELD_LABELS[f] ?? f} {badge(f)}
        </label>
        {control}
        {error ? (
          <p className="text-xs text-red-600" role="alert">
            {error}
          </p>
        ) : issue ? (
          <p className={issue.kind === "missing" ? "text-xs text-red-600" : "text-xs text-amber-700"}>{issue.message}</p>
        ) : note ? (
          <p className="text-xs text-slate-500">{note}</p>
        ) : null}
      </div>
    );
  };
  const input = (f: FieldName, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <Input
      id={`f-${f}`}
      aria-label={FIELD_LABELS[f] ?? f}
      value={values[f]}
      onChange={(e) => set(f, e.target.value)}
      disabled={readOnly}
      aria-invalid={!!errors[f] || issueFor(f)?.kind === "missing" || undefined}
      {...props}
    />
  );

  return (
    <form onSubmit={submit} className="space-y-6" noValidate>
      <fieldset className="grid gap-4 sm:grid-cols-2" disabled={readOnly}>
        <legend className="sr-only">Supplier and dates</legend>
        {(["supplier_name", "invoice_number"] as const).map((f) => block(f, input(f, { maxLength: f === "supplier_name" ? 200 : 100 })))}
        {(["invoice_date", "due_date"] as const).map((f) => block(f, input(f, { type: "date" })))}
      </fieldset>

      <fieldset className="grid gap-4 sm:grid-cols-4" disabled={readOnly}>
        <legend className="mb-2 text-sm font-semibold text-slate-900">Amounts</legend>
        {block(
          "currency",
          <Select id="f-currency" aria-label="Currency" value={currency} onChange={(e) => set("currency", e.target.value)} disabled={readOnly || lockCurrency}>
            {[...new Set([currency, ...CURRENCIES])].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>,
          undefined,
          lockCurrency ? "Locked: payments are recorded in this currency." : undefined,
        )}
        {(["subtotal", "tax_amount", "total_amount"] as const).map((f) => block(f, input(f, { inputMode: "decimal", placeholder: "0.00" })))}
        {totalsMismatch && (
          <Alert tone="warning" className="sm:col-span-4">
            Subtotal + tax = {sum} {currency}, which does not match the total of {values.total_amount} {currency}. Check the document; the
            values are saved exactly as you enter them.
          </Alert>
        )}
      </fieldset>

      <fieldset disabled={readOnly}>
        <legend className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-900">
          Line items {badge("line_items")}
        </legend>
        {rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-slate-500">
                  <th className="py-1 pr-2 font-medium">Description</th>
                  <th className="w-20 py-1 pr-2 font-medium">Qty</th>
                  <th className="w-28 py-1 pr-2 font-medium">Unit price</th>
                  <th className="w-20 py-1 pr-2 font-medium">Tax %</th>
                  <th className="w-28 py-1 pr-2 font-medium">Amount</th>
                  <th className="w-10" />
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.key}>
                    {(["description", "quantity", "unit_price", "tax_rate", "amount"] as const).map((k) => (
                      <td key={k} className="py-1 pr-2">
                        <Input
                          aria-label={`Line ${i + 1} ${k.replace("_", " ")}`}
                          value={r[k]}
                          maxLength={k === "description" ? 1000 : 24}
                          inputMode={k === "description" ? undefined : "decimal"}
                          onChange={(e) => setRows((all) => all.map((x) => (x.key === r.key ? { ...x, [k]: e.target.value } : x)))}
                        />
                      </td>
                    ))}
                    <td>
                      <Button
                        type="button"
                        size="icon"
                        variant="ghost"
                        aria-label={`Remove line ${i + 1}`}
                        onClick={() => setRows((all) => all.filter((x) => x.key !== r.key))}
                      >
                        <Trash2 />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {errors.line_items && (
          <p className="mt-1 text-xs text-red-600" role="alert">
            {errors.line_items}
          </p>
        )}
        {!readOnly && rows.length < 200 && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-2"
            onClick={() =>
              setRows((all) => [...all, { key: `new-${Date.now()}-${all.length}`, description: "", quantity: "", unit_price: "", tax_rate: "", amount: "" }])
            }
          >
            <Plus /> Add line
          </Button>
        )}
      </fieldset>

      <details className="rounded-lg border border-slate-200 p-4" open={creating ? undefined : true}>
        <summary className="cursor-pointer text-sm font-semibold text-slate-900">Supplier details, category and notes</summary>
        <fieldset className="mt-4 grid gap-4 sm:grid-cols-2" disabled={readOnly}>
          {(["supplier_email", "supplier_phone", "supplier_tax_id", "payment_reference"] as const).map((f) =>
            block(f, input(f, { maxLength: f === "payment_reference" ? 140 : 200, type: f === "supplier_email" ? "email" : "text" })),
          )}
          {block(
            "supplier_address",
            <Textarea id="f-supplier_address" aria-label="Supplier address" value={values.supplier_address} maxLength={1000} rows={2} onChange={(e) => set("supplier_address", e.target.value)} />,
            "sm:col-span-2",
          )}
          <Field label="Category" htmlFor="f-category_id">
            <Select id="f-category_id" value={values.category_id} onChange={(e) => set("category_id", e.target.value)}>
              <option value="">Uncategorised</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Description" htmlFor="f-description">
            <Input id="f-description" value={values.description} maxLength={5000} onChange={(e) => set("description", e.target.value)} />
          </Field>
          <Field label="Internal notes" htmlFor="f-notes" className="sm:col-span-2">
            <Textarea id="f-notes" value={values.notes} maxLength={5000} rows={3} onChange={(e) => set("notes", e.target.value)} />
          </Field>
        </fieldset>
      </details>

      {!readOnly && (
        <div className="flex flex-wrap items-center justify-end gap-2">
          {submitted && blockingErrors.length > 0 && <span className="mr-auto text-sm text-red-600">Fix the highlighted fields first.</span>}
          {extraActions?.({ dirty, payload: buildPayload })}
          <Button type="submit" loading={busy} disabled={!creating && !dirty}>
            {submitLabel}
          </Button>
        </div>
      )}
    </form>
  );
}
