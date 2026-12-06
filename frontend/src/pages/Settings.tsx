import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Crown, Pencil, Plus, Sparkles, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { actionLabel, QueryError } from "@/components/common";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlay";
import { Alert, Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useAuth, useWorkspace } from "@/lib/auth";
import { useCategories, useDocumentTitle, useExtractionStatus } from "@/lib/hooks";
import type { ActivityItem, Category, Member, Role } from "@/lib/types";
import { CURRENCIES, formatDate, timeAgo } from "@/lib/utils";

function timeZones(current: string): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (k: string) => string[] };
  const zones = intl.supportedValuesOf?.("timeZone") ?? ["UTC", "Europe/London", "Europe/Kyiv", "Europe/Berlin", "America/New_York"];
  return [...new Set([current, "UTC", ...zones])];
}

function WorkspaceTab() {
  const { workspace, can, path } = useWorkspace();
  const { reload, user } = useAuth();
  const navigate = useNavigate();
  const [name, setName] = useState(workspace.name);
  const [currency, setCurrency] = useState(workspace.default_currency);
  const [tz, setTz] = useState(workspace.timezone);
  const [deleting, setDeleting] = useState(false);
  const [confirmName, setConfirmName] = useState("");
  const [password, setPassword] = useState("");
  const admin = can("admin");
  const save = useMutation({
    mutationFn: () => api(path(""), { method: "PATCH", body: { name, default_currency: currency, timezone: tz } }),
    onSuccess: async () => {
      toast.success("Workspace updated");
      await reload();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(path(""), { method: "DELETE", body: { confirm_name: confirmName, password } }),
    onSuccess: async () => {
      toast.success("Workspace deleted");
      await reload();
      navigate("/app");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>General</CardTitle>
          <CardDescription>The time zone decides what "today" is for due dates and overdue status.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="grid max-w-2xl gap-4 sm:grid-cols-2">
            <Field label="Workspace name" htmlFor="ws-name" className="sm:col-span-2">
              <Input id="ws-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} disabled={!admin} required />
            </Field>
            <Field label="Default currency" htmlFor="ws-cur" hint="Used when a document shows no currency. Existing invoices keep their own currency.">
              <Select id="ws-cur" value={currency} onChange={(e) => setCurrency(e.target.value)} disabled={!admin}>
                {[...new Set([currency, ...CURRENCIES])].map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </Select>
            </Field>
            <Field label="Time zone" htmlFor="ws-tz">
              <Select id="ws-tz" value={tz} onChange={(e) => setTz(e.target.value)} disabled={!admin}>
                {timeZones(tz).map((z) => (
                  <option key={z}>{z}</option>
                ))}
              </Select>
            </Field>
            {admin && (
              <div className="sm:col-span-2">
                <Button type="submit" loading={save.isPending} disabled={!name.trim()}>
                  Save
                </Button>
              </div>
            )}
          </form>
        </CardContent>
      </Card>
      {workspace.role === "owner" && (
        <Card className="border-red-200">
          <CardHeader>
            <CardTitle className="text-red-700">Delete workspace</CardTitle>
            <CardDescription>Permanently deletes every invoice, payment, document and member link in this workspace.</CardDescription>
          </CardHeader>
          <CardContent>
            <Button variant="destructive" onClick={() => setDeleting(true)}>
              <Trash2 /> Delete workspace
            </Button>
          </CardContent>
        </Card>
      )}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete “${workspace.name}”?`}
        description="This cannot be undone. Export anything you need first."
        confirmLabel="Delete permanently"
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
      >
        <div className="space-y-3">
          <Field label={`Type the workspace name (${workspace.name})`} htmlFor="del-name">
            <Input id="del-name" value={confirmName} onChange={(e) => setConfirmName(e.target.value)} autoComplete="off" />
          </Field>
          <Field label={`Your password (${user?.email})`} htmlFor="del-pw">
            <Input id="del-pw" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
          </Field>
        </div>
      </ConfirmDialog>
    </div>
  );
}

const ROLE_HELP: Record<Role, string> = {
  owner: "Everything, including deleting the workspace and transferring ownership.",
  admin: "Manage settings, members (editors and viewers), and delete invoices, payments and documents.",
  editor: "Upload, review, edit and confirm invoices; record payments; manage categories.",
  viewer: "Read-only access to invoices, documents, analytics and exports.",
};

function MembersTab() {
  const { id, path, can, workspace } = useWorkspace();
  const { user, reload } = useAuth();
  const qc = useQueryClient();
  const members = useQuery({ queryKey: ["ws", id, "members"], queryFn: () => api<Member[]>(path("/members")) });
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [removing, setRemoving] = useState<Member | null>(null);
  const [transfer, setTransfer] = useState<Member | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["ws", id, "members"] });
  const add = useMutation({
    mutationFn: () => api(path("/members"), { body: { email: email.trim(), role } }),
    onSuccess: () => {
      toast.success("Member added");
      setEmail("");
      refresh();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const change = useMutation({
    mutationFn: ({ m, r }: { m: Member; r: Role }) => api(path(`/members/${m.id}`), { method: "PATCH", body: { role: r } }),
    onSuccess: () => {
      toast.success("Role changed");
      refresh();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (m: Member) => api(path(`/members/${m.id}`), { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Member removed");
      setRemoving(null);
      refresh();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const handOver = useMutation({
    mutationFn: (m: Member) => api(path("/transfer-ownership"), { body: { user_id: m.user_id } }),
    onSuccess: async () => {
      toast.success("Ownership transferred");
      setTransfer(null);
      refresh();
      await reload();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const assignable: Role[] = workspace.role === "owner" ? ["viewer", "editor", "admin"] : ["viewer", "editor"];

  return (
    <div className="space-y-6">
      {can("admin") && (
        <Card>
          <CardHeader>
            <CardTitle>Add a member</CardTitle>
            <CardDescription>The person must already have an InvoicePilot account with this email.</CardDescription>
          </CardHeader>
          <CardContent>
            <form
              className="flex flex-wrap items-end gap-3"
              onSubmit={(e) => {
                e.preventDefault();
                add.mutate();
              }}
            >
              <Field label="Email" htmlFor="m-email" className="min-w-60 flex-1">
                <Input id="m-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
              </Field>
              <Field label="Role" htmlFor="m-role">
                <Select id="m-role" value={role} onChange={(e) => setRole(e.target.value as Role)}>
                  {assignable.map((r) => (
                    <option key={r} value={r} className="capitalize">
                      {r}
                    </option>
                  ))}
                </Select>
              </Field>
              <Button type="submit" loading={add.isPending} disabled={!email.trim()}>
                <Plus /> Add
              </Button>
            </form>
            <p className="mt-2 text-xs text-slate-500">{ROLE_HELP[role]}</p>
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Members</CardTitle>
        </CardHeader>
        <CardContent>
          {members.isLoading ? (
            <Skeleton className="h-32" />
          ) : members.isError ? (
            <QueryError error={members.error} onRetry={() => members.refetch()} />
          ) : (
            <ul className="divide-y divide-slate-100">
              {members.data!.map((m) => {
                const self = m.user_id === user?.id;
                const editable = !self && m.role !== "owner" && can("admin") && (workspace.role === "owner" || m.role !== "admin");
                return (
                  <li key={m.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-slate-900">
                        {m.full_name || m.email} {self && <span className="text-xs text-slate-500">(you)</span>}
                      </p>
                      <p className="text-xs text-slate-500">
                        {m.email} · since {formatDate(m.created_at)}
                      </p>
                    </div>
                    {editable ? (
                      <Select aria-label={`Role for ${m.email}`} className="w-32" value={m.role} onChange={(e) => change.mutate({ m, r: e.target.value as Role })}>
                        {assignable.map((r) => (
                          <option key={r} value={r}>
                            {r}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      <Badge tone={m.role === "owner" ? "indigo" : "neutral"} className="capitalize">
                        {m.role === "owner" && <Crown />}
                        {m.role}
                      </Badge>
                    )}
                    {workspace.role === "owner" && !self && (
                      <Button size="sm" variant="ghost" onClick={() => setTransfer(m)}>
                        Make owner
                      </Button>
                    )}
                    {editable && (
                      <Button size="icon" variant="ghost" aria-label={`Remove ${m.email}`} onClick={() => setRemoving(m)}>
                        <Trash2 />
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Remove ${removing?.email}?`}
        description="They immediately lose access to this workspace. Invoices they created stay."
        confirmLabel="Remove"
        onConfirm={() => removing && remove.mutate(removing)}
        loading={remove.isPending}
      />
      <ConfirmDialog
        open={!!transfer}
        onOpenChange={(o) => !o && setTransfer(null)}
        title={`Make ${transfer?.email} the owner?`}
        description="You become an admin. Only the new owner can transfer ownership back or delete the workspace."
        confirmLabel="Transfer ownership"
        onConfirm={() => transfer && handOver.mutate(transfer)}
        loading={handOver.isPending}
      />
    </div>
  );
}

function CategoryDialog({ category, open, onOpenChange }: { category: Category | null; open: boolean; onOpenChange: (o: boolean) => void }) {
  const { id, path } = useWorkspace();
  const qc = useQueryClient();
  const [name, setName] = useState(category?.name ?? "");
  const [color, setColor] = useState(category?.color ?? "#6366f1");
  const save = useMutation({
    mutationFn: () =>
      category
        ? api(path(`/categories/${category.id}`), { method: "PATCH", body: { name, color } })
        : api(path("/categories"), { body: { name, color } }),
    onSuccess: () => {
      toast.success(category ? "Category updated" : "Category added");
      qc.invalidateQueries({ queryKey: ["ws", id, "categories"] });
      onOpenChange(false);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={category ? "Edit category" : "New category"}>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Name" htmlFor="c-name">
            <Input id="c-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} required autoFocus />
          </Field>
          <Field label="Colour" htmlFor="c-color">
            <Input id="c-color" type="color" className="h-10 w-20 p-1" value={color} onChange={(e) => setColor(e.target.value)} />
          </Field>
          <div className="flex justify-end">
            <Button type="submit" loading={save.isPending} disabled={!name.trim()}>
              Save
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function CategoriesTab() {
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const categories = useCategories();
  const [editing, setEditing] = useState<Category | null | "new">(null);
  const [deleting, setDeleting] = useState<Category | null>(null);
  const remove = useMutation({
    mutationFn: (c: Category) => api(path(`/categories/${c.id}`), { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Category deleted");
      setDeleting(null);
      qc.invalidateQueries({ queryKey: ["ws", id, "categories"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <div>
          <CardTitle>Categories</CardTitle>
          <CardDescription>Used for filtering and the spend-by-category chart.</CardDescription>
        </div>
        {can("editor") && (
          <Button size="sm" onClick={() => setEditing("new")}>
            <Plus /> New category
          </Button>
        )}
      </CardHeader>
      <CardContent>
        {categories.isLoading ? (
          <Skeleton className="h-32" />
        ) : categories.isError ? (
          <QueryError error={categories.error} />
        ) : (
          <ul className="divide-y divide-slate-100">
            {categories.data!.map((c) => (
              <li key={c.id} className="flex items-center gap-3 py-2.5 text-sm">
                <span className="size-3 rounded-full" style={{ backgroundColor: c.color }} aria-hidden />
                <span className="flex-1 font-medium">{c.name}</span>
                <span className="text-xs text-slate-500">{c.invoice_count ?? 0} invoices</span>
                {can("editor") && (
                  <Button size="icon" variant="ghost" aria-label={`Edit ${c.name}`} onClick={() => setEditing(c)}>
                    <Pencil />
                  </Button>
                )}
                {can("admin") && (
                  <Button size="icon" variant="ghost" aria-label={`Delete ${c.name}`} onClick={() => setDeleting(c)}>
                    <Trash2 />
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      {editing && <CategoryDialog category={editing === "new" ? null : editing} open={!!editing} onOpenChange={(o) => !o && setEditing(null)} />}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete “${deleting?.name}”?`}
        description="Invoices in this category become uncategorised. No invoices are deleted."
        onConfirm={() => deleting && remove.mutate(deleting)}
        loading={remove.isPending}
      />
    </Card>
  );
}

function ExtractionTab() {
  const status = useExtractionStatus();
  if (status.isLoading) return <Skeleton className="h-40" />;
  if (status.isError) return <QueryError error={status.error} />;
  const s = status.data!;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sparkles className="size-4 text-indigo-600" /> Document extraction
        </CardTitle>
        <CardDescription>Configured by the server operator with environment variables. Keys are never shown in the app.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <Alert tone={s.ai_enabled ? "success" : "info"} title={s.provider_label}>
          {s.message}
        </Alert>
        <dl className="grid gap-2 sm:grid-cols-2">
          <div>
            <dt className="text-xs text-slate-500">Mode</dt>
            <dd>{s.mode === "ai" ? "AI extraction (PDFs and images)" : s.mode === "local_text" ? "Built-in PDF text reader" : "Disabled"}</dd>
          </div>
          {s.model && (
            <div>
              <dt className="text-xs text-slate-500">Model</dt>
              <dd className="font-mono text-xs">{s.model}</dd>
            </div>
          )}
          <div>
            <dt className="text-xs text-slate-500">AI extractions per workspace per 24 h</dt>
            <dd>{s.daily_ai_limit_per_workspace}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Values below this confidence need explicit review</dt>
            <dd>{Math.round(s.low_confidence_threshold * 100)}%</dd>
          </div>
        </dl>
        <p className="text-xs text-slate-500">
          Extracted values are suggestions. They are only saved as final when a person confirms the invoice, and document text is treated as
          data: instructions written inside an invoice are ignored.
        </p>
      </CardContent>
    </Card>
  );
}

function ActivityTab() {
  const { id, path, can } = useWorkspace();
  const q = useQuery({ queryKey: ["ws", id, "activity", "full"], queryFn: () => api<{ items: ActivityItem[] }>(path("/activity?limit=100")) });
  if (q.isLoading) return <Skeleton className="h-60" />;
  if (q.isError) return <QueryError error={q.error} />;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Activity log</CardTitle>
        <CardDescription>The last 100 actions in this workspace{can("admin") ? ", with IP addresses (visible to admins only)" : ""}.</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="divide-y divide-slate-100 text-sm">
          {q.data!.items.map((a) => (
            <li key={a.id} className="flex flex-wrap justify-between gap-2 py-2">
              <span>
                <span className="font-medium">{a.actor}</span> {actionLabel(a.action)}
              </span>
              <span className="text-xs text-slate-500" title={formatDate(a.created_at)}>
                {timeAgo(a.created_at)}
                {a.ip_address ? ` · ${a.ip_address}` : ""}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

export default function Settings() {
  useDocumentTitle("Settings");
  const [tab, setTab] = useState("workspace");
  return (
    <div>
      <PageHeader title="Settings" description="Workspace, team, categories and extraction." />
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="workspace">Workspace</TabsTrigger>
          <TabsTrigger value="members">Members</TabsTrigger>
          <TabsTrigger value="categories">Categories</TabsTrigger>
          <TabsTrigger value="extraction">Extraction</TabsTrigger>
          <TabsTrigger value="activity">Activity</TabsTrigger>
        </TabsList>
        <TabsContent value="workspace" className="mt-4">
          <WorkspaceTab />
        </TabsContent>
        <TabsContent value="members" className="mt-4">
          <MembersTab />
        </TabsContent>
        <TabsContent value="categories" className="mt-4">
          <CategoriesTab />
        </TabsContent>
        <TabsContent value="extraction" className="mt-4">
          <ExtractionTab />
        </TabsContent>
        <TabsContent value="activity" className="mt-4">
          <ActivityTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}
