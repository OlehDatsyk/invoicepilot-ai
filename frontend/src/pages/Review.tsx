import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ClipboardCheck, Upload } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Pagination, QueryError } from "@/components/common";
import { InvoiceTable } from "@/components/InvoiceTable";
import { Button } from "@/components/ui/button";
import { Alert, EmptyState, PageHeader, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useExtractionStatus } from "@/lib/hooks";
import type { InvoiceList } from "@/lib/types";

export default function Review() {
  useDocumentTitle("Review queue");
  const { id, path, can } = useWorkspace();
  const [page, setPage] = useState(1);
  const extraction = useExtractionStatus();
  const list = useQuery({
    queryKey: ["ws", id, "review", page],
    queryFn: () => api<InvoiceList>(path(`/invoices?status=pending_review&sort=created_at&order=asc&page_size=25&page=${page}`)),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });

  return (
    <div className="space-y-4">
      <PageHeader
        title="Review queue"
        description="Drafts and automatically read invoices wait here until a person checks and confirms them. Unconfirmed invoices are not counted in totals or reports."
        actions={
          can("editor") && (
            <Button asChild>
              <Link to="/app/upload">
                <Upload /> Upload more
              </Link>
            </Button>
          )
        }
      />
      {extraction.data && (
        <Alert tone="info">
          <strong>{extraction.data.provider_label}.</strong> {extraction.data.message}
        </Alert>
      )}
      {list.isLoading ? (
        <Skeleton className="h-80" />
      ) : list.isError ? (
        <QueryError error={list.error} onRetry={() => list.refetch()} />
      ) : list.data!.items.length === 0 ? (
        <EmptyState icon={<ClipboardCheck />} title="Nothing to review" description="Every invoice in this workspace has been confirmed." />
      ) : (
        <>
          <p className="text-sm text-slate-600">Oldest first. Open an invoice to compare it with the original document.</p>
          <InvoiceTable items={list.data!.items} />
          <Pagination page={page} pageSize={25} total={list.data!.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}
