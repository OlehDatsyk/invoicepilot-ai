import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Download, FileUp, Loader2, UploadCloud, XCircle } from "lucide-react";
import { type DragEvent, useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { ExtractionBadge, QueryError } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Alert, Card, CardContent, CardDescription, CardHeader, CardTitle, PageHeader } from "@/components/ui/primitives";
import { api, downloadFile, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useExtractionStatus, useInvalidateInvoices } from "@/lib/hooks";
import type { DocumentInfo, UploadResult } from "@/lib/types";
import { cn, formatBytes, formatDate } from "@/lib/utils";

const ACCEPT: Record<string, string> = { pdf: "application/pdf", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg" };
const MAX_MB = 10;

interface Item {
  key: string;
  file: File;
  state: "waiting" | "uploading" | "done" | "error";
  error?: string;
  result?: UploadResult;
}

/** Quick client-side check; the server validates again (type sniffing, structure, size, active content). */
export function precheck(file: File): string | null {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (!ACCEPT[ext]) return "Only PDF, PNG and JPG files are accepted.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_MB * 1024 * 1024) return `The file is larger than ${MAX_MB} MB.`;
  return null;
}

function UnattachedDocuments() {
  const { id, path } = useWorkspace();
  const q = useQuery({
    queryKey: ["ws", id, "documents", "unattached"],
    queryFn: () => api<{ total: number; items: DocumentInfo[] }>(path("/documents?unattached=true&page_size=50")),
  });
  if (q.isError) return <QueryError error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data?.items.length) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Documents without an invoice</CardTitle>
        <CardDescription>Files kept when their invoice was deleted. They remain private to this workspace.</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="divide-y divide-slate-100 text-sm">
          {q.data.items.map((d) => (
            <li key={d.id} className="flex items-center justify-between gap-2 py-2">
              <span className="min-w-0 truncate">
                {d.filename} <span className="text-xs text-slate-500">· {formatBytes(d.size_bytes)} · {formatDate(d.created_at)}</span>
              </span>
              <Button
                size="icon"
                variant="ghost"
                aria-label={`Download ${d.filename}`}
                onClick={() => downloadFile(path(`/documents/${d.id}/download`), d.filename).catch((e) => toast.error(errorMessage(e)))}
              >
                <Download />
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

export default function Upload() {
  useDocumentTitle("Upload");
  const { path, can } = useWorkspace();
  const extraction = useExtractionStatus();
  const invalidate = useInvalidateInvoices();
  const [items, setItems] = useState<Item[]>([]);
  const [dragging, setDragging] = useState(false);
  const [extract, setExtract] = useState(true);
  const inputRef = useRef<HTMLInputElement>(null);
  const busy = items.some((i) => i.state === "uploading");

  const update = (key: string, patch: Partial<Item>) => setItems((all) => all.map((i) => (i.key === key ? { ...i, ...patch } : i)));

  const addFiles = async (files: FileList | File[]) => {
    const list = Array.from(files).slice(0, 20);
    const fresh: Item[] = list.map((file, n) => ({ key: `${Date.now()}-${n}-${file.name}`, file, state: "waiting" }));
    setItems((all) => [...fresh, ...all]);
    // Upload one at a time so a large batch does not trip the server's rate limit all at once.
    for (const item of fresh) {
      const problem = precheck(item.file);
      if (problem) {
        update(item.key, { state: "error", error: problem });
        continue;
      }
      update(item.key, { state: "uploading" });
      try {
        const form = new FormData();
        form.append("file", item.file);
        form.append("extract", String(extract));
        const result = await api<UploadResult>(path("/documents"), { form });
        update(item.key, { state: "done", result });
      } catch (e) {
        update(item.key, { state: "error", error: errorMessage(e) });
      }
    }
    invalidate();
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (!busy && e.dataTransfer.files.length) void addFiles(e.dataTransfer.files);
  };

  if (!can("editor")) return <Alert tone="warning">Your role can view invoices but not upload them.</Alert>;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PageHeader
        title="Upload invoices"
        description="PDF, PNG or JPG, up to 10 MB each. Each file becomes a draft invoice in the review queue; the original is stored privately and unchanged."
      />
      {extraction.data && (
        <Alert tone={extraction.data.ai_enabled ? "success" : "info"} title={extraction.data.provider_label}>
          {extraction.data.message}
          {extraction.data.ai_enabled && extraction.data.model && <span className="block text-xs">Model: {extraction.data.model}</span>}
        </Alert>
      )}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          "flex flex-col items-center justify-center rounded-xl border-2 border-dashed bg-white px-6 py-14 text-center transition-colors",
          dragging ? "border-indigo-500 bg-indigo-50" : "border-slate-300",
        )}
      >
        <UploadCloud className="mb-3 size-10 text-indigo-500" aria-hidden />
        <p className="font-medium text-slate-900">Drag and drop invoices here</p>
        <p className="mt-1 text-sm text-slate-500">or</p>
        <Button className="mt-3" onClick={() => inputRef.current?.click()} disabled={busy}>
          <FileUp /> Choose files
        </Button>
        <input
          ref={inputRef}
          type="file"
          className="sr-only"
          accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
          multiple
          aria-label="Choose invoice files"
          onChange={(e) => {
            if (e.target.files?.length) void addFiles(e.target.files);
            e.target.value = "";
          }}
        />
        {extraction.data?.mode !== "disabled" && (
          <label className="mt-4 flex items-center gap-2 text-sm text-slate-600">
            <input type="checkbox" checked={extract} onChange={(e) => setExtract(e.target.checked)} />
            Read the documents automatically after upload
          </label>
        )}
      </div>

      {items.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>This session</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-slate-100">
              {items.map((item) => (
                <li key={item.key} className="flex flex-wrap items-start gap-3 py-3 text-sm">
                  <span className="mt-0.5">
                    {item.state === "uploading" || item.state === "waiting" ? (
                      <Loader2 className="size-4 animate-spin text-slate-400" />
                    ) : item.state === "done" ? (
                      <CheckCircle2 className="size-4 text-emerald-600" />
                    ) : (
                      <XCircle className="size-4 text-red-600" />
                    )}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium text-slate-900">{item.file.name}</p>
                    <p className="text-xs text-slate-500">{formatBytes(item.file.size)}</p>
                    {item.error && <p className="mt-1 text-red-700">{item.error}</p>}
                    {item.result?.extraction.message && <p className="mt-1 text-slate-600">{item.result.extraction.message}</p>}
                    {item.result && item.result.duplicate_files.length > 0 && (
                      <p className="mt-1 flex items-center gap-1 text-amber-800">
                        <AlertTriangle className="size-4" /> This exact file was uploaded before ({formatDate(item.result.duplicate_files[0].uploaded_at)}).
                        {item.result.duplicate_files[0].invoice_id && (
                          <Link className="underline" to={`/app/invoices/${item.result.duplicate_files[0].invoice_id}`}>
                            Open the earlier invoice
                          </Link>
                        )}
                      </p>
                    )}
                  </div>
                  {item.result && (
                    <div className="flex items-center gap-2">
                      <ExtractionBadge status={item.result.extraction.status} />
                      <Button asChild size="sm" variant="outline">
                        <Link to={`/app/invoices/${item.result.invoice_id}`}>Review</Link>
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
      <UnattachedDocuments />
    </div>
  );
}
