import { useMutation } from "@tanstack/react-query";
import { LogOut, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/overlay";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, Field, Input, PageHeader } from "@/components/ui/primitives";
import { api, errorMessage, setAccessToken } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useDocumentTitle } from "@/lib/hooks";
import { formatDate } from "@/lib/utils";
import { passwordProblems } from "./Auth";

export default function ProfilePage() {
  useDocumentTitle("Profile");
  const { user, reload, logout } = useAuth();
  const navigate = useNavigate();
  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deletePassword, setDeletePassword] = useState("");
  const problems = passwordProblems(next);

  const saveProfile = useMutation({
    mutationFn: () => api("/api/auth/me", { method: "PATCH", body: { full_name: fullName } }),
    onSuccess: async () => {
      await reload();
      toast.success("Profile saved");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const changePassword = useMutation({
    mutationFn: () => api<{ access_token?: string }>("/api/auth/change-password", { body: { current_password: current, new_password: next } }),
    onSuccess: (r) => {
      if (r?.access_token) setAccessToken(r.access_token);
      setCurrent("");
      setNext("");
      toast.success("Password changed. Other sessions were signed out.");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const logoutAll = useMutation({
    mutationFn: () => api("/api/auth/logout-all", { method: "POST" }),
    onSuccess: async () => {
      await logout();
      navigate("/login");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const deleteAccount = useMutation({
    mutationFn: () => api("/api/auth/me", { method: "DELETE", body: { password: deletePassword } }),
    onSuccess: async () => {
      await logout();
      toast.success("Your account was deleted");
      navigate("/");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  const submitProfile = (e: FormEvent) => {
    e.preventDefault();
    saveProfile.mutate();
  };
  const submitPassword = (e: FormEvent) => {
    e.preventDefault();
    if (!problems.length) changePassword.mutate();
  };

  return (
    <>
      <PageHeader title="Profile" description={`${user?.email} · member since ${formatDate(user?.created_at)}`} />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Your details</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={submitProfile} className="space-y-4">
              <Field label="Full name" htmlFor="p-name">
                <Input id="p-name" value={fullName} onChange={(e) => setFullName(e.target.value)} maxLength={200} autoComplete="name" />
              </Field>
              <Field label="Email" htmlFor="p-email" hint="Email changes are not supported.">
                <Input id="p-email" value={user?.email ?? ""} disabled />
              </Field>
              <div className="flex justify-end">
                <Button type="submit" loading={saveProfile.isPending}>
                  Save
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Change password</CardTitle>
            <CardDescription>Signs out all your other sessions.</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={submitPassword} className="space-y-4">
              <input type="hidden" autoComplete="username" value={user?.email ?? ""} readOnly />
              <Field label="Current password" htmlFor="p-current">
                <Input id="p-current" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
              </Field>
              <Field
                label="New password"
                htmlFor="p-new"
                hint="At least 10 characters with 3 of: lowercase, uppercase, digit, symbol."
                error={next && problems.length ? `Needs ${problems.join(" and ")}.` : null}
              >
                <Input id="p-new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
              </Field>
              <div className="flex justify-end">
                <Button type="submit" loading={changePassword.isPending} disabled={!current || problems.length > 0}>
                  Change password
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Sessions</CardTitle>
            <CardDescription>Sign out on every device, including this one.</CardDescription>
          </CardHeader>
          <CardContent>
            <Button variant="outline" onClick={() => logoutAll.mutate()} loading={logoutAll.isPending}>
              <LogOut /> Sign out everywhere
            </Button>
          </CardContent>
        </Card>
        <Card className="border-red-200">
          <CardHeader>
            <CardTitle className="text-red-700">Delete account</CardTitle>
            <CardDescription>
              Removes your account and conversations. Workspaces you own must be deleted or transferred first.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Button variant="destructive" onClick={() => setDeleteOpen(true)}>
              <Trash2 /> Delete account
            </Button>
          </CardContent>
        </Card>
      </div>
      <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <DialogContent title="Delete your account?" description="This cannot be undone.">
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              deleteAccount.mutate();
            }}
          >
            <input type="hidden" autoComplete="username" value={user?.email ?? ""} readOnly />
            <Field label="Confirm with your password" htmlFor="del-pass">
              <Input id="del-pass" type="password" autoComplete="current-password" value={deletePassword} onChange={(e) => setDeletePassword(e.target.value)} />
            </Field>
            <div className="flex justify-end">
              <Button type="submit" variant="destructive" loading={deleteAccount.isPending} disabled={!deletePassword}>
                Delete my account
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
