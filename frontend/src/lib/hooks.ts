import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, fetchBlob } from "./api";
import { useWorkspace } from "./auth";
import type { Category, ExtractionStatus, InvoiceDetail } from "./types";

export interface PublicConfig {
  registration_enabled: boolean;
  password_reset_email_enabled: boolean;
}

export function usePublicConfig() {
  return useQuery({
    queryKey: ["public-config"],
    queryFn: () => api<PublicConfig>("/api/auth/config", { auth: false }),
    staleTime: Infinity,
  });
}

export function useCategories() {
  const { id, path } = useWorkspace();
  return useQuery({ queryKey: ["ws", id, "categories"], queryFn: () => api<Category[]>(path("/categories")) });
}

export function useExtractionStatus() {
  const { id, path } = useWorkspace();
  return useQuery({
    queryKey: ["ws", id, "extraction-status"],
    queryFn: () => api<ExtractionStatus>(path("/extraction/status")),
    staleTime: 60_000,
  });
}

export function useInvoice(invoiceId: string | undefined) {
  const { id, path } = useWorkspace();
  return useQuery({
    queryKey: ["ws", id, "invoice", invoiceId],
    queryFn: () => api<InvoiceDetail>(path(`/invoices/${invoiceId}`)),
    enabled: !!invoiceId,
    // Poll while a document is still being read so extracted values appear without a reload.
    refetchInterval: (q) =>
      q.state.data?.documents.some((d) => d.extraction_status === "queued" || d.extraction_status === "processing") ? 2500 : false,
  });
}

/** Invalidate everything that depends on invoices/payments after a change. */
export function useInvalidateInvoices() {
  const qc = useQueryClient();
  const { id } = useWorkspace();
  return () =>
    qc.invalidateQueries({
      predicate: (q) =>
        q.queryKey[0] === "ws" &&
        q.queryKey[1] === id &&
        ["invoice", "invoices", "dashboard", "payments", "analytics", "documents", "suppliers", "activity", "review"].includes(
          String(q.queryKey[2]),
        ),
    });
}

/**
 * Load a protected document as a blob: URL for previewing. The URL is revoked when the component
 * unmounts, and the file is never reachable without the user's token.
 */
export function useDocumentBlob(documentPath: string | null) {
  const [state, setState] = useState<{ url: string | null; error: string | null; loading: boolean }>({
    url: null,
    error: null,
    loading: !!documentPath,
  });
  useEffect(() => {
    if (!documentPath) return;
    let url: string | null = null;
    let cancelled = false;
    setState({ url: null, error: null, loading: true });
    fetchBlob(documentPath)
      .then(({ blob }) => {
        if (cancelled) return;
        url = URL.createObjectURL(blob);
        setState({ url, error: null, loading: false });
      })
      .catch((e: unknown) => {
        if (!cancelled) setState({ url: null, error: e instanceof Error ? e.message : "Could not load the file", loading: false });
      });
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [documentPath]);
  return state;
}

export function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} · InvoicePilot AI` : "InvoicePilot AI";
  }, [title]);
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}
