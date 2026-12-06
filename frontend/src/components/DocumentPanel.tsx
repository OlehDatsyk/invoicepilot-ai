import { useMutation } from "@tanstack/react-query";
import { Download, FileWarning, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ExtractionBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/overlay";
import { Alert, Skeleton } from "@/components/ui/primitives";
import { api, downloadFile, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentBlob, useInvalidateInvoices } from "@/lib/hooks";
import type { DocumentInfo } from "@/lib/types";
import { formatBytes, formatDate } from "@/lib/utils";

/** Side-by-side preview of the original file. The file is loaded with the user's token into a blob: URL. */
export function DocumentPanel({ documents, canReextract }: { documents: DocumentInfo[]; canReextract: boolean }) {
  const { path, can } = useWorkspace();
  const [selected, setSelected] = useState(0);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const invalidate = useInvalidateInvoices();
  const doc = documents[Math.min(selected, documents.length - 1)];
  const preview = useDocumentBlob(doc ? path(`/documents/${doc.id}/download?disposition=inline`) : null);

  const reextract = useMutation({
    mutationFn: () => api(path(`/documents/${doc!.id}/extract`), { method: "POST" }),
    onSuccess: () => {
      toast.success("Extraction queued");
      invalidate();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(path(`/documents/${doc!.id}`), { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Document deleted");
      setConfirmDelete(false);
      setSelected(0);
      invalidate();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  if (!doc)
    return (
      <div className="flex h-full min-h-60 flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">
        <FileWarning className="mb-2 size-6 text-slate-400" />
        No document attached. You can attach the original file from the Upload page.
      </div>
    );

  return (
    <div className="flex flex-col gap-3">
      {documents.length > 1 && (
        <div className="flex flex-wrap gap-1" role="tablist" aria-label="Attached documents">
          {documents.map((d, i) => (
            <Button key={d.id} size="sm" variant={i === selected ? "default" : "outline"} role="tab" aria-selected={i === selected} onClick={() => setSelected(i)}>
              {d.filename}
            </Button>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <div className="min-w-0">
          <p className="truncate font-medium text-slate-900" title={doc.filename}>
            {doc.filename}
          </p>
          <p className="text-xs text-slate-500">
            {formatBytes(doc.size_bytes)}
            {doc.page_count ? ` · ${doc.page_count} page${doc.page_count === 1 ? "" : "s"}` : ""} · uploaded {formatDate(doc.created_at)}
          </p>
        </div>
        <div className="flex items-center gap-1">
          <ExtractionBadge status={doc.extraction_status} />
          <Button
            size="icon"
            variant="ghost"
            aria-label="Download original"
            onClick={() => downloadFile(path(`/documents/${doc.id}/download`), doc.filename).catch((e) => toast.error(errorMessage(e)))}
          >
            <Download />
          </Button>
          {canReextract && can("editor") && (
            <Button
              size="icon"
              variant="ghost"
              aria-label="Read document again"
              title="Run extraction again (values you typed or edited are kept)"
              loading={reextract.isPending}
              disabled={doc.extraction_status === "queued" || doc.extraction_status === "processing"}
              onClick={() => reextract.mutate()}
            >
              <RefreshCw />
            </Button>
          )}
          {can("admin") && (
            <Button size="icon" variant="ghost" aria-label="Delete document" onClick={() => setConfirmDelete(true)}>
              <Trash2 />
            </Button>
          )}
        </div>
      </div>
      {doc.extraction_error && (
        <Alert tone={doc.extraction_status === "failed" ? "error" : "info"}>{doc.extraction_error}</Alert>
      )}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-100">
        {preview.loading ? (
          <Skeleton className="h-[70vh] rounded-none" />
        ) : preview.error ? (
          <div className="p-6 text-sm text-red-700">{preview.error}</div>
        ) : doc.content_type === "application/pdf" ? (
          // The blob is typed application/pdf (validated server-side), so the browser's PDF viewer renders it.
          // No `sandbox` attribute: Chromium refuses to show PDFs inside sandboxed frames.
          <iframe title={`Preview of ${doc.filename}`} src={preview.url ?? undefined} className="h-[70vh] w-full bg-white" />
        ) : (
          <img src={preview.url ?? undefined} alt={`Invoice document ${doc.filename}`} className="mx-auto max-h-[70vh] w-auto object-contain" />
        )}
      </div>
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title="Delete this document?"
        description="The original file is permanently removed. The invoice and its values stay."
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
      />
    </div>
  );
}
