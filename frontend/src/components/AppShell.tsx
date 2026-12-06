import { useMutation, useQuery } from "@tanstack/react-query";
import {
  BarChart3,
  Check,
  ChevronsUpDown,
  ClipboardCheck,
  FileDown,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  Plus,
  ReceiptText,
  Settings,
  Upload,
  User as UserIcon,
  Wallet,
  X,
} from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/overlay";
import { Badge, Field, Input, Select } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useAuth, useWorkspace } from "@/lib/auth";
import type { InvoiceList, Workspace } from "@/lib/types";
import { CURRENCIES, cn } from "@/lib/utils";

const NAV = [
  { to: "/app", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/app/invoices", label: "Invoices", icon: FileText },
  { to: "/app/upload", label: "Upload", icon: Upload },
  { to: "/app/review", label: "Review queue", icon: ClipboardCheck, badge: "review" as const },
  { to: "/app/payments", label: "Payments", icon: Wallet },
  { to: "/app/analytics", label: "Analytics", icon: BarChart3 },
  { to: "/app/reports", label: "Reports & exports", icon: FileDown },
  { to: "/app/settings", label: "Settings", icon: Settings },
];

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 font-semibold text-slate-900", className)}>
      <span className="flex size-7 items-center justify-center rounded-lg bg-indigo-600 text-white">
        <ReceiptText className="size-4" aria-hidden />
      </span>
      InvoicePilot AI
    </span>
  );
}

export function CreateWorkspaceDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const { reload, selectWorkspace } = useAuth();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [currency, setCurrency] = useState("GBP");
  const create = useMutation({
    mutationFn: () =>
      api<Workspace>("/api/workspaces", {
        body: { name, default_currency: currency, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" },
      }),
    onSuccess: async (ws) => {
      await reload();
      selectWorkspace(ws.id);
      onOpenChange(false);
      setName("");
      toast.success(`Workspace “${ws.name}” created`);
      navigate("/app");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate();
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Create workspace" description="Each workspace keeps its invoices, documents, payments and members completely separate.">
        <form onSubmit={submit} className="space-y-4">
          <Field label="Name" htmlFor="ws-name">
            <Input id="ws-name" value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} autoFocus />
          </Field>
          <Field label="Default currency" htmlFor="ws-currency" hint="Used when a document does not show a currency. Totals are never converted between currencies.">
            <Select id="ws-currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
              {CURRENCIES.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          </Field>
          <div className="flex justify-end">
            <Button type="submit" loading={create.isPending} disabled={!name.trim()}>
              Create workspace
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function WorkspaceSwitcher() {
  const { workspaces, workspace, selectWorkspace } = useAuth();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            className="flex w-full items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-left text-sm hover:bg-slate-50"
            aria-label="Switch workspace"
          >
            <span className="flex size-6 shrink-0 items-center justify-center rounded bg-indigo-100 text-xs font-semibold text-indigo-700">
              {(workspace?.name ?? "?").slice(0, 1).toUpperCase()}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium text-slate-900">{workspace?.name ?? "No workspace"}</span>
              {workspace && <span className="block text-xs capitalize text-slate-500">{workspace.role}</span>}
            </span>
            <ChevronsUpDown className="size-4 text-slate-400" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-64">
          <DropdownMenuLabel>Workspaces</DropdownMenuLabel>
          {workspaces.map((w) => (
            <DropdownMenuItem
              key={w.id}
              onSelect={() => {
                selectWorkspace(w.id);
                navigate("/app");
              }}
            >
              <span className="min-w-0 flex-1 truncate">{w.name}</span>
              <Badge className="capitalize">{w.role}</Badge>
              {w.id === workspace?.id && <Check className="text-indigo-600" />}
            </DropdownMenuItem>
          ))}
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setCreating(true)}>
            <Plus /> New workspace
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <CreateWorkspaceDialog open={creating} onOpenChange={setCreating} />
    </>
  );
}

function UserMenu() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-sm hover:bg-slate-100" aria-label="Account menu">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-200 text-sm font-semibold text-slate-700">
            {(user?.full_name || user?.email || "?").slice(0, 1).toUpperCase()}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium text-slate-900">{user?.full_name || "Account"}</span>
            <span className="block truncate text-xs text-slate-500">{user?.email}</span>
          </span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top" className="w-56">
        <DropdownMenuItem onSelect={() => navigate("/app/profile")}>
          <UserIcon /> Profile
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={async () => {
            await logout();
            navigate("/login");
          }}
        >
          <LogOut /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function PendingBadge() {
  const { id, path } = useWorkspace();
  const pending = useQuery({
    queryKey: ["ws", id, "review", "count"],
    queryFn: () => api<InvoiceList>(path("/invoices?status=pending_review&page_size=1")),
    refetchInterval: 30_000,
  });
  const n = pending.data?.total ?? 0;
  if (!n) return null;
  return (
    <span className="ml-auto rounded-full bg-amber-500 px-1.5 text-xs font-semibold text-white" aria-label={`${n} waiting for review`}>
      {n}
    </span>
  );
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { workspace } = useAuth();
  return (
    <div className="flex h-full flex-col gap-4 p-4">
      <Link to="/app" onClick={onNavigate} className="px-1">
        <Logo />
      </Link>
      <WorkspaceSwitcher />
      <nav className="flex flex-1 flex-col gap-0.5 overflow-y-auto" aria-label="Main">
        {NAV.map(({ to, label, icon: Icon, end, badge }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                isActive ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
              )
            }
          >
            <Icon className="size-4" aria-hidden />
            {label}
            {badge && workspace && <PendingBadge />}
          </NavLink>
        ))}
      </nav>
      <UserMenu />
    </div>
  );
}

function NoWorkspace() {
  const [open, setOpen] = useState(false);
  return (
    <div className="mx-auto max-w-md py-24 text-center">
      <h1 className="text-xl font-semibold text-slate-900">You are not a member of any workspace</h1>
      <p className="mt-2 text-sm text-slate-500">Create a workspace to start tracking invoices, or ask an admin to add you.</p>
      <Button className="mt-6" onClick={() => setOpen(true)}>
        <Plus /> Create workspace
      </Button>
      <CreateWorkspaceDialog open={open} onOpenChange={setOpen} />
    </div>
  );
}

export default function AppShell() {
  const { workspace } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);
  return (
    <div className="min-h-screen bg-slate-50">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 border-r border-slate-200 bg-white lg:block">
        <Sidebar />
      </aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button className="absolute inset-0 bg-slate-900/40" aria-label="Close menu" onClick={() => setMobileOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 bg-white shadow-xl">
            <button
              className="absolute right-3 top-4 rounded-md p-1 text-slate-500 hover:bg-slate-100"
              onClick={() => setMobileOpen(false)}
              aria-label="Close menu"
            >
              <X className="size-5" />
            </button>
            <Sidebar onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      )}
      <div className="lg:pl-64">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur lg:hidden">
          <Button variant="ghost" size="icon" onClick={() => setMobileOpen(true)} aria-label="Open menu">
            <Menu />
          </Button>
          <Logo />
        </header>
        <main className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
          {workspace ? <Outlet key={workspace.id} /> : <NoWorkspace />}
        </main>
      </div>
    </div>
  );
}
