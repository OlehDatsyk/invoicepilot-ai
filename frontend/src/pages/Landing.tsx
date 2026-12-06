import { BarChart3, CopyCheck, FileSearch, Lock, ShieldCheck, Wallet } from "lucide-react";
import { Link } from "react-router";
import { Logo } from "@/components/AppShell";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { useDocumentTitle } from "@/lib/hooks";

const FEATURES = [
  {
    icon: FileSearch,
    title: "Capture with review",
    text: "Upload PDF, PNG or JPG invoices. With an AI provider configured, fields are extracted with a confidence score for each value. Nothing is saved as final until a person checks it.",
  },
  {
    icon: CopyCheck,
    title: "Duplicate warnings",
    text: "The same file, the same supplier and number, or the same amount on nearby dates are flagged before you pay twice.",
  },
  {
    icon: Wallet,
    title: "Payments and overdue",
    text: "Record full or partial payments. Balances and overdue status are calculated exactly, per currency, in your workspace's time zone.",
  },
  {
    icon: BarChart3,
    title: "Analytics from real records",
    text: "Monthly spend, suppliers, categories and tax are computed from confirmed invoices only, with CSV and PDF exports.",
  },
  {
    icon: Lock,
    title: "Private documents",
    text: "Files are stored privately and streamed only to signed-in members of the workspace. There are no public links.",
  },
  {
    icon: ShieldCheck,
    title: "Teams and roles",
    text: "Owner, admin, editor and viewer roles. Every workspace is isolated, and important actions are logged.",
  },
];

export default function Landing() {
  useDocumentTitle("");
  const { status } = useAuth();
  const signedIn = status === "authenticated";
  return (
    <div className="min-h-screen bg-white">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <Logo />
        <nav className="flex items-center gap-2">
          {signedIn ? (
            <Button asChild>
              <Link to="/app">Open app</Link>
            </Button>
          ) : (
            <>
              <Button asChild variant="ghost">
                <Link to="/login">Sign in</Link>
              </Button>
              <Button asChild>
                <Link to="/register">Create account</Link>
              </Button>
            </>
          )}
        </nav>
      </header>
      <main>
        <section className="mx-auto max-w-4xl px-6 pb-16 pt-12 text-center sm:pt-20">
          <h1 className="text-4xl font-bold tracking-tight text-slate-900 sm:text-5xl">Supplier invoices, under control.</h1>
          <p className="mx-auto mt-5 max-w-2xl text-lg text-slate-600">
            InvoicePilot AI helps small teams capture invoices, check extracted data, track what is paid and what is overdue, and see where
            the money goes.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Button asChild size="lg">
              <Link to={signedIn ? "/app" : "/register"}>{signedIn ? "Go to dashboard" : "Get started"}</Link>
            </Button>
            {!signedIn && (
              <Button asChild size="lg" variant="outline">
                <Link to="/login">Sign in</Link>
              </Button>
            )}
          </div>
          <p className="mt-4 text-xs text-slate-500">
            AI extraction is optional and needs the operator's own provider key. Without one, invoices are entered manually.
          </p>
        </section>
        <section className="border-t border-slate-100 bg-slate-50 py-16">
          <div className="mx-auto grid max-w-6xl gap-6 px-6 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <div key={title} className="rounded-xl border border-slate-200 bg-white p-6">
                <div className="mb-3 inline-flex rounded-lg bg-indigo-50 p-2 text-indigo-600">
                  <Icon className="size-5" aria-hidden />
                </div>
                <h2 className="font-semibold text-slate-900">{title}</h2>
                <p className="mt-2 text-sm leading-relaxed text-slate-600">{text}</p>
              </div>
            ))}
          </div>
        </section>
      </main>
      <footer className="mx-auto max-w-6xl px-6 py-8 text-center text-xs text-slate-500">
        InvoicePilot AI · Open-source software provided under the MIT License. Not accounting or tax advice.
      </footer>
    </div>
  );
}
