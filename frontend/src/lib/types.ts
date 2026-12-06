export type Role = "viewer" | "editor" | "admin" | "owner";

export interface User {
  id: string;
  email: string;
  full_name: string;
  last_workspace_id: string | null;
  created_at: string;
}

export interface Workspace {
  id: string;
  name: string;
  description: string;
  default_currency: string;
  timezone: string;
  role: Role;
  created_at: string;
}

export type InvoiceStatus = "pending_review" | "paid" | "partially_paid" | "overdue" | "unpaid";
export type FieldSource = "extracted" | "edited" | "manual" | "default";

export interface InvoiceSummary {
  id: string;
  invoice_number: string | null;
  supplier_name: string | null;
  invoice_date: string | null;
  due_date: string | null;
  currency: string;
  subtotal: string | null;
  tax_amount: string | null;
  total_amount: string | null;
  amount_paid: string;
  outstanding: string | null;
  payment_status: "unpaid" | "partially_paid" | "paid";
  status: InvoiceStatus;
  days_overdue: number | null;
  review_status: "needs_review" | "confirmed";
  source: "manual" | "upload";
  category_id: string | null;
  category_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface LineItem {
  id?: string;
  description: string;
  quantity: string | null;
  unit_price: string | null;
  tax_rate: string | null;
  amount: string | null;
  confidence?: number | null;
}

export interface Payment {
  id: string;
  invoice_id: string;
  amount: string;
  currency: string;
  paid_on: string;
  method: string;
  reference: string;
  notes: string;
  recorded_by: string | null;
  created_at: string;
  supplier_name?: string | null;
  invoice_number?: string | null;
}

export interface DocumentInfo {
  id: string;
  invoice_id: string | null;
  filename: string;
  content_type: string;
  size_bytes: number;
  page_count: number | null;
  sha256: string;
  scan_status: string;
  extraction_status: "not_requested" | "queued" | "processing" | "completed" | "failed" | "unavailable";
  extraction_provider: string;
  extraction_error: string;
  created_at: string;
}

export interface ReviewIssue {
  field: string;
  kind: "missing" | "low_confidence" | "inconsistent" | "unverified";
  message: string;
}

export interface DuplicateMatch {
  invoice_id: string;
  invoice_number: string | null;
  supplier_name: string | null;
  invoice_date: string | null;
  total_amount: string | null;
  currency: string;
  reasons: string[];
  messages: string[];
  confidence: "high" | "medium" | "low";
  dismissed: boolean;
}

export interface InvoiceDetail extends InvoiceSummary {
  supplier_email: string | null;
  supplier_phone: string | null;
  supplier_address: string | null;
  supplier_tax_id: string | null;
  payment_reference: string | null;
  description: string | null;
  notes: string | null;
  paid_on: string | null;
  line_items: LineItem[];
  field_sources: Record<string, FieldSource>;
  field_confidence: Record<string, number | null>;
  extraction_warnings: string[];
  extraction_provider: string | null;
  totals_check: "ok" | "mismatch" | "incomplete";
  line_items_check: "ok" | "mismatch" | "none";
  review_issues: ReviewIssue[];
  confirmed_at: string | null;
  payments: Payment[];
  documents: DocumentInfo[];
  possible_duplicates: DuplicateMatch[];
}

export interface CurrencyTotal {
  currency: string;
  count: number;
  total: string;
  outstanding: string;
}

export interface InvoiceList {
  total: number;
  page: number;
  page_size: number;
  items: InvoiceSummary[];
  totals_by_currency: CurrencyTotal[];
}

export interface Category {
  id: string;
  name: string;
  color: string;
  invoice_count?: number;
}

export interface ExtractionStatus {
  provider: string;
  provider_label: string;
  mode: "disabled" | "local_text" | "ai";
  ai_enabled: boolean;
  supports_images: boolean;
  configured_ai_providers: string[];
  model: string | null;
  daily_ai_limit_per_workspace: number;
  low_confidence_threshold: number;
  message: string;
}

export interface StatusTotals {
  currency: string;
  invoice_count: number;
  total_value: string;
  paid_amount: string;
  outstanding_amount: string;
  overdue_amount: string;
  tax_amount: string;
  paid_count: number;
  unpaid_count: number;
  partially_paid_count: number;
  overdue_count: number;
}

export interface ActivityItem {
  id: string;
  action: string;
  actor: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
  ip_address?: string | null;
}

export interface Dashboard {
  today: string;
  primary_currency: string;
  currencies: string[];
  totals: StatusTotals[];
  pending_review_count: number;
  processing_documents: number;
  monthly: Record<string, number | string>[];
  upcoming: InvoiceSummary[];
  overdue: InvoiceSummary[];
  recent_activity: ActivityItem[];
}

export interface NamedTotal {
  name: string;
  invoice_count: number;
  total: string;
  color?: string;
}

export interface Analytics {
  currency: string;
  date_from: string;
  date_to: string;
  available_currencies: string[];
  summary: StatusTotals | null;
  monthly: { month: string; total: string; subtotal: string; tax: string; invoice_count: number; paid: string }[];
  by_supplier: NamedTotal[];
  by_category: NamedTotal[];
  tax: {
    net_total: string;
    tax_total: string;
    gross_total: string;
    invoices_without_tax_amount: number;
    by_effective_rate: { rate: string; invoice_count: number; net: string; tax: string }[];
  };
  paid_vs_unpaid: { paid: string; outstanding_not_overdue: string; overdue: string };
}

export interface Member {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  created_at: string;
}

export interface Supplier {
  key: string;
  name: string;
  invoice_count: number;
  totals: { currency: string; total: string; outstanding: string }[];
  last_invoice_date: string | null;
}

export interface UploadResult {
  document: DocumentInfo;
  invoice_id: string;
  duplicate_files: { document_id: string; filename: string; invoice_id: string | null; uploaded_at: string }[];
  extraction: { status: DocumentInfo["extraction_status"]; message: string | null };
}
