import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { InvoiceForm, type InvoicePayload } from "@/components/InvoiceForm";
import { Button } from "@/components/ui/button";
import { Alert, Card, CardContent, PageHeader } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useCategories, useDocumentTitle, useInvalidateInvoices } from "@/lib/hooks";
import type { InvoiceDetail } from "@/lib/types";

export default function InvoiceNew() {
  useDocumentTitle("New invoice");
  const { path, workspace, can } = useWorkspace();
  const categories = useCategories();
  const navigate = useNavigate();
  const invalidate = useInvalidateInvoices();
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: (body: InvoicePayload) => api<InvoiceDetail>(path("/invoices"), { body }),
    onSuccess: (inv) => {
      invalidate();
      toast.success(inv.review_status === "confirmed" ? "Invoice saved" : "Draft saved for review");
      navigate(`/app/invoices/${inv.id}`);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  if (!can("editor")) return <Alert tone="warning">Your role can view invoices but not add them.</Alert>;

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader
        title="Add invoice manually"
        description="Required to save as final: supplier, invoice date, currency and total. Anything else can be added later. Save as a draft if details are missing."
      />
      {error && (
        <Alert tone="error" className="mb-4">
          {error}
        </Alert>
      )}
      <Card>
        <CardContent className="pt-5">
          <InvoiceForm
            invoice={null}
            defaultCurrency={workspace.default_currency}
            categories={categories.data ?? []}
            submitLabel="Save invoice"
            busy={create.isPending}
            onSubmit={(body) => {
              setError(null);
              create.mutate({ ...body, save_as_draft: false });
            }}
            extraActions={({ payload }) => (
              <Button
                type="button"
                variant="outline"
                disabled={create.isPending}
                onClick={() => {
                  const body = payload();
                  if (body) {
                    setError(null);
                    create.mutate({ ...body, save_as_draft: true });
                  }
                }}
              >
                Save as draft
              </Button>
            )}
          />
        </CardContent>
      </Card>
    </div>
  );
}
