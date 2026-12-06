import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SourceBadge, StatusBadge } from "@/components/common";
import { InvoiceForm } from "@/components/InvoiceForm";
import type { InvoiceDetail } from "@/lib/types";

const extracted: InvoiceDetail = {
  id: "inv-1",
  invoice_number: "INV-1",
  supplier_name: "Northwind Ltd",
  invoice_date: "2026-11-01",
  due_date: "2026-12-01",
  currency: "GBP",
  subtotal: "100.00",
  tax_amount: "20.00",
  total_amount: "120.00",
  amount_paid: "0.00",
  outstanding: "120.00",
  payment_status: "unpaid",
  status: "pending_review",
  days_overdue: null,
  review_status: "needs_review",
  source: "upload",
  category_id: null,
  category_name: null,
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
  supplier_email: null,
  supplier_phone: null,
  supplier_address: null,
  supplier_tax_id: null,
  payment_reference: null,
  description: "",
  notes: "",
  paid_on: null,
  line_items: [],
  field_sources: { supplier_name: "extracted", total_amount: "extracted", currency: "default" },
  field_confidence: { supplier_name: 0.97, total_amount: 0.42 },
  extraction_warnings: [],
  extraction_provider: "anthropic",
  totals_check: "ok",
  line_items_check: "none",
  review_issues: [{ field: "total_amount", kind: "low_confidence", message: "Low extraction confidence (42%)." }],
  confirmed_at: null,
  payments: [],
  documents: [],
  possible_duplicates: [],
};

describe("InvoiceForm", () => {
  it("shows provenance and confidence for extracted values", () => {
    render(
      <InvoiceForm invoice={extracted} issues={extracted.review_issues} defaultCurrency="GBP" categories={[]} submitLabel="Save" onSubmit={() => {}} />,
    );
    expect(screen.getByText("97%")).toBeInTheDocument();
    expect(screen.getByText("42%")).toBeInTheDocument();
    expect(screen.getByText("Workspace default")).toBeInTheDocument();
    expect(screen.getByText(/Low extraction confidence/)).toBeInTheDocument();
  });

  it("submits only the fields that changed", async () => {
    const onSubmit = vi.fn();
    render(<InvoiceForm invoice={extracted} defaultCurrency="GBP" categories={[]} submitLabel="Save" onSubmit={onSubmit} />);
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    const total = screen.getByLabelText(/^Total/);
    await userEvent.clear(total);
    await userEvent.type(total, "121.50");
    await userEvent.click(save);
    expect(onSubmit).toHaveBeenCalledWith({ total_amount: "121.50" });
  });

  it("blocks amounts with too many decimals and warns about totals", async () => {
    const onSubmit = vi.fn();
    render(<InvoiceForm invoice={extracted} defaultCurrency="GBP" categories={[]} submitLabel="Save" onSubmit={onSubmit} />);
    const total = screen.getByLabelText(/^Total/);
    await userEvent.clear(total);
    await userEvent.type(total, "120.005");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByText(/allows 2 decimal places/)).toBeInTheDocument();
    expect(screen.getByText(/does not match the total/)).toBeInTheDocument();
  });

  it("creates with every field when there is no invoice yet", async () => {
    const onSubmit = vi.fn();
    render(<InvoiceForm invoice={null} defaultCurrency="EUR" categories={[]} submitLabel="Create" onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText(/^Supplier$/), "Acme");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    const body = onSubmit.mock.calls[0][0];
    expect(body.supplier_name).toBe("Acme");
    expect(body.currency).toBe("EUR");
    expect(body.total_amount).toBeNull();
    expect(body.line_items).toEqual([]);
  });

  it("is read-only for viewers", () => {
    render(<InvoiceForm invoice={extracted} defaultCurrency="GBP" categories={[]} submitLabel="Save" readOnly onSubmit={() => {}} />);
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    expect(screen.getByLabelText(/^Supplier$/)).toBeDisabled();
  });
});

describe("badges", () => {
  it("labels statuses for people", () => {
    render(<StatusBadge status="overdue" daysOverdue={4} />);
    expect(screen.getByText("Overdue")).toBeInTheDocument();
    expect(screen.getByText(/4d/)).toBeInTheDocument();
  });
  it("marks low-confidence extracted values", () => {
    const { container } = render(<SourceBadge source="extracted" confidence={0.5} />);
    expect(container.textContent).toContain("50%");
    expect(container.innerHTML).toContain("amber");
  });
});
