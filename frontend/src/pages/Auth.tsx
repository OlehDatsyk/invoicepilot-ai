import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { Logo } from "@/components/AppShell";
import { Button } from "@/components/ui/button";
import { Alert, Card, Field, Input, Select } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useDocumentTitle, usePublicConfig } from "@/lib/hooks";
import { CURRENCIES } from "@/lib/utils";

export function passwordProblems(password: string): string[] {
  const problems: string[] = [];
  if (password.length < 10) problems.push("at least 10 characters");
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((re) => re.test(password)).length;
  if (classes < 3) problems.push("3 of: lowercase, uppercase, digit, symbol");
  return problems;
}

/** Only allow in-app redirects to prevent open redirects via ?next=. */
export function safeNext(next: string | null): string {
  if (next && next.startsWith("/app") && !next.startsWith("//")) return next;
  return "/app";
}

function AuthLayout({ title, subtitle, children, footer }: { title: string; subtitle?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  useDocumentTitle(title);
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-12">
      <Link to="/" className="mb-6">
        <Logo />
      </Link>
      <Card className="w-full max-w-sm p-6">
        <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
        <div className="mt-6">{children}</div>
      </Card>
      {footer && <div className="mt-4 text-sm text-slate-600">{footer}</div>}
    </div>
  );
}

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const config = usePublicConfig();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await login(email.trim(), password);
      navigate(safeNext(params.get("next")), { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title="Sign in"
      subtitle="Welcome back."
      footer={
        config.data?.registration_enabled !== false && (
          <>
            No account?{" "}
            <Link className="font-medium text-indigo-700 hover:underline" to="/register">
              Create one
            </Link>
          </>
        )
      }
    >
      <form onSubmit={submit} className="space-y-4" noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <Field label="Email" htmlFor="email">
          <Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </Field>
        <Field label="Password" htmlFor="password">
          <Input
            id="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </Field>
        <div className="flex justify-end">
          <Link to="/forgot-password" className="text-sm text-indigo-700 hover:underline">
            Forgot password?
          </Link>
        </div>
        <Button type="submit" className="w-full" loading={loading} disabled={!email || !password}>
          Sign in
        </Button>
      </form>
    </AuthLayout>
  );
}

export function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const config = usePublicConfig();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [currency, setCurrency] = useState("GBP");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const problems = passwordProblems(password);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (problems.length) return;
    setError(null);
    setLoading(true);
    try {
      await register(email.trim(), password, fullName.trim(), workspaceName.trim() || undefined, currency);
      toast.success("Account created");
      navigate("/app", { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  if (config.data && !config.data.registration_enabled) {
    return (
      <AuthLayout title="Registration is closed" footer={<Link className="text-indigo-700 hover:underline" to="/login">Back to sign in</Link>}>
        <p className="text-sm text-slate-600">New sign-ups are disabled on this server. Ask an administrator to invite you.</p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Create your account"
      subtitle="You get your own workspace right away."
      footer={
        <>
          Already registered?{" "}
          <Link className="font-medium text-indigo-700 hover:underline" to="/login">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="space-y-4" noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <Field label="Full name" htmlFor="full-name">
          <Input id="full-name" autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} maxLength={200} />
        </Field>
        <Field label="Email" htmlFor="email">
          <Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </Field>
        <Field
          label="Password"
          htmlFor="password"
          hint="At least 10 characters with 3 of: lowercase, uppercase, digit, symbol."
          error={password && problems.length ? `Needs ${problems.join(" and ")}.` : null}
        >
          <Input
            id="password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </Field>
        <Field label="Workspace name (optional)" htmlFor="workspace">
          <Input id="workspace" value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} maxLength={120} placeholder="My workspace" />
        </Field>
        <Field label="Main currency" htmlFor="currency" hint="Used when a document does not show a currency. You can change it later.">
          <Select id="currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
            {CURRENCIES.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
        </Field>
        <Button type="submit" className="w-full" loading={loading} disabled={!email || problems.length > 0}>
          Create account
        </Button>
      </form>
    </AuthLayout>
  );
}

export function ForgotPasswordPage() {
  const config = usePublicConfig();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      await api("/api/auth/password-reset/request", { body: { email: email.trim() }, auth: false });
      setSent(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="We will email you a link that is valid for a short time."
      footer={<Link className="text-indigo-700 hover:underline" to="/login">Back to sign in</Link>}
    >
      {sent ? (
        <Alert tone="success" title="Check your inbox">
          If an account exists for that address, a reset link is on its way.
          {config.data && !config.data.password_reset_email_enabled && (
            <span className="mt-2 block text-xs">
              Email delivery is not configured on this server, so no email will arrive. Ask an administrator for help.
            </span>
          )}
        </Alert>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          {error && <Alert tone="error">{error}</Alert>}
          {config.data && !config.data.password_reset_email_enabled && (
            <Alert tone="warning">
              Email is not configured on this server, so reset emails cannot be delivered. In local development the
              link is printed to the server console.
            </Alert>
          )}
          <Field label="Email" htmlFor="email">
            <Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </Field>
          <Button type="submit" className="w-full" loading={loading} disabled={!email}>
            Send reset link
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const problems = passwordProblems(password);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (problems.length) return;
    setLoading(true);
    setError(null);
    try {
      await api("/api/auth/password-reset/confirm", { body: { token, new_password: password }, auth: false });
      toast.success("Password updated. Please sign in.");
      navigate("/login", { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  if (!token) {
    return (
      <AuthLayout title="Invalid link" footer={<Link className="text-indigo-700 hover:underline" to="/forgot-password">Request a new link</Link>}>
        <p className="text-sm text-slate-600">This reset link is missing its token.</p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Choose a new password" subtitle="All other sessions will be signed out.">
      <form onSubmit={submit} className="space-y-4" noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <Field
          label="New password"
          htmlFor="password"
          hint="At least 10 characters with 3 of: lowercase, uppercase, digit, symbol."
          error={password && problems.length ? `Needs ${problems.join(" and ")}.` : null}
        >
          <Input id="password" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </Field>
        <Button type="submit" className="w-full" loading={loading} disabled={problems.length > 0}>
          Update password
        </Button>
      </form>
    </AuthLayout>
  );
}
