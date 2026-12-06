# InvoicePilot AI

Invoice management for small teams: upload supplier invoices (PDF, PNG, JPG), let AI or the built-in
PDF reader pre-fill the details, review every value against the original document, then track
payments and see where the money goes.

![CI](https://github.com/OlehDatsyk/invoicepilot-ai/actions/workflows/ci.yml/badge.svg)
[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/OlehDatsyk/invoicepilot-ai)

> **Status: v1.0.0, a well-tested portfolio/MVP project - not a certified accounting system.**
> It has 109 backend tests, 18 frontend tests, a live smoke test and a written security review, but it
> has not had an external security audit, load testing or accounting review. Read
> [PROJECT_REVIEW.md](PROJECT_REVIEW.md) for the known limitations before trusting it with real data.

## Features

**Invoices**
- Dashboard with totals per currency (invoiced, paid, outstanding, overdue), a monthly chart,
  upcoming/overdue lists and recent activity.
- Invoice list with search, filters (status, supplier, category, currency, dates, amounts), sorting
  and pagination. Filters live in the URL, so a filtered view can be bookmarked.
- Manual entry or "save as draft", line items, categories, notes, supplier details.
- **Duplicate warnings**: same supplier + invoice number, same file, same amount and date, or same
  amount within a week. Warnings can be dismissed per pair.

**Upload and extraction**
- PDF/PNG/JPG upload (10 MB default). Files are checked by extension, magic bytes and declared type;
  PDFs with JavaScript, launch actions or embedded files, encrypted PDFs, oversized images and
  decompression bombs are rejected. Optional ClamAV scanning that fails closed.
- Extraction runs in a durable PostgreSQL queue (survives restarts) with retries and back-off.
- **Providers**: Anthropic Claude, OpenAI or Google Gemini (any one key enables AI/OCR, including
  scans and photos). **No key needed to start**: digital PDFs are read by a free local text reader
  with conservative rules and capped confidence; scans and photos are entered by hand.
- Every value carries its **source** (extracted, edited, manual, workspace default) and the
  extractor's **confidence**. Edited values are never overwritten by a later extraction.
- **Review step**: missing required fields block confirmation; low-confidence, unverified or
  inconsistent values (totals that do not add up, due date before invoice date, credit notes) must be
  explicitly acknowledged. The original document is shown next to the form.
- Daily AI-extraction cap per workspace, page limit and image downscaling to keep costs bounded.

**Payments and money**
- Partial payments, "mark fully paid", payment methods and references, overpayment protection.
  Status (unpaid, partially paid, paid, overdue) is recalculated from payments; "overdue" uses the
  workspace's time zone.
- Money is stored as `NUMERIC` and handled as `Decimal` end to end, rounded to each currency's minor
  unit (JPY 0, GBP 2, KWD 3). Amounts travel as strings, and totals are **per currency** - nothing is
  converted or summed across currencies. Only confirmed invoices count.

**Analytics and exports**
- Monthly invoiced/paid/tax, top suppliers, spend by category, tax summary - per currency.
- CSV exports of invoices and payments (Excel-safe: formula injection neutralised, UTF-8 BOM) and a
  PDF summary report. Original documents can be downloaded by workspace members.

**Accounts and teams**
- Email + password (Argon2), short-lived access token kept in memory, rotating httpOnly refresh
  cookie with reuse detection, password reset (SMTP optional), sign out everywhere.
- Multiple workspaces per user, each with its own currency, time zone and categories.
- Roles: **owner** > **admin** > **editor** > **viewer**. Every query is scoped to the workspace;
  other workspaces' data returns 404.
- Audit trail of invoice, payment, document and membership changes.

## Screens

Landing - Dashboard - Invoices - Upload - Review queue - Invoice detail (document + form + payments)
- Payments - Analytics - Reports & exports - Settings (workspace, members, categories, extraction,
activity) - Profile.

## Architecture

```
Browser (React SPA) ──HTTPS──▶ FastAPI (one process)
                                ├─ /api/*  REST API (auth, workspaces, invoices, documents, reports)
                                ├─ /*      built SPA (static files + SPA fallback)
                                └─ extraction worker thread ──▶ AI provider (optional)
                                          │
                                PostgreSQL: data + job queue + documents (STORAGE_BACKEND=database)
                                or a private S3-compatible bucket (STORAGE_BACKEND=s3)
```

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL 14+ (17 recommended), psycopg 3 |
| Extraction | `anthropic` SDK (Claude, structured JSON output), OpenAI and Gemini over HTTPS, `pypdf` local reader |
| Documents | `pypdf`, Pillow (validation, downscaling), ReportLab (PDF report) |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, shadcn-style components (Radix), TanStack Query, Recharts, Lucide |
| Tests | pytest (real PostgreSQL, all AI calls mocked), Vitest + Testing Library |
| Delivery | Docker (single image), Docker Compose, GitHub Actions CI, Render Blueprint |

## Quick start

**Easiest (Docker Desktop):** double-click **`Start App.bat`** (Windows) or
**`Start App (Mac).command`** (macOS). It creates a `.env` with random secrets, builds the image,
starts PostgreSQL and the app, and opens <http://localhost:8096>.

Or by hand:

```bash
cp .env.example .env          # then set JWT_SECRET_KEY and POSTGRES_PASSWORD
docker compose up --build     # http://localhost:8096
```

For local development without Docker for the app itself, see [INSTRUCTION.md](INSTRUCTION.md).

## Commands

| Task | Command (from the folder shown) |
|---|---|
| Backend tests | `backend/`: `pytest` (needs PostgreSQL; see INSTRUCTION.md) |
| Backend lint / format / types | `backend/`: `ruff check . && ruff format --check . && mypy app` |
| Migrations | `backend/`: `alembic upgrade head` |
| API dev server | `backend/`: `uvicorn app.main:get_app --factory --reload` |
| Frontend dev server | `frontend/`: `npm run dev` (proxies `/api` to port 8000) |
| Frontend checks | `frontend/`: `npm run lint && npm run typecheck && npm test && npm run build` |
| Live smoke test | `backend/`: `python scripts/smoke_test.py https://your-deployment` |

## Configuration

All settings are environment variables; [`.env.example`](.env.example) documents every one. The most
important:

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | local PostgreSQL | `postgresql+psycopg://...` (`postgres://` URLs are accepted) |
| `JWT_SECRET_KEY` | dev value | **Required in production**, 32+ random characters |
| `APP_ENV` | `development` | `production` enables secure cookies, HSTS, hides API docs |
| `STORAGE_BACKEND` | `database` | `database`, `local` (persistent volume) or `s3` (private bucket) |
| `EXTRACTION_PROVIDER` | `auto` | `auto`, `anthropic`, `openai`, `gemini`, `pdf_text`, `none` |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` | empty | Optional; any one enables AI/OCR |
| `AI_DAILY_EXTRACTIONS_PER_WORKSPACE` | `50` | Cost cap |
| `LOW_CONFIDENCE_THRESHOLD` | `0.8` | Below this a value must be acknowledged |
| `EMBEDDED_WORKER` | `true` | Run the extraction worker inside the web process |
| `MALWARE_SCANNER` | `none` | `clamav` to scan uploads with clamd |
| `SMTP_*` | empty | Password-reset emails (without SMTP the reset link is only logged in development) |

## Deployment

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/OlehDatsyk/invoicepilot-ai)

The button opens Render with this repository's free Blueprint. Sign in, review the two resources
(both on the **Free** plan), leave the optional AI-key and SMTP fields empty for a $0 deployment, and
click **Deploy Blueprint**.

[`render.yaml`](render.yaml) is a **free-tier** Render Blueprint: one Docker web service plus a free
PostgreSQL database. Uploaded invoices are stored **privately in PostgreSQL**, never on Render's
ephemeral disk and never behind a public URL. If your Render account already has its one free
database, use [`render-external-db.yaml`](render-external-db.yaml) with Neon or Supabase. Step-by-step
instructions, free-tier limits and the S3 option are in [INSTRUCTION.md](INSTRUCTION.md#deploy-to-render).

Live demo: none yet. A URL is added here only after a deployment passes `scripts/smoke_test.py`.

## AI and cost

- Tests never call a real AI API: the Anthropic client is replaced by a fake and OpenAI/Gemini HTTP
  goes through a mock transport.
- Without keys the app costs nothing to run. With a key, each extraction is one model call billed by
  the provider; the daily cap, page limit and image downscaling bound the spend.
- The default Claude model is `claude-opus-5-5` (best accuracy). Set `ANTHROPIC_MODEL` to a cheaper
  model if cost matters more. `ANTHROPIC_REFUSAL_FALLBACK=true` (default) lets the API retry a declined
  request on a fallback model, which may be billed at that model's rates; set it to `false` to turn
  that off.
- Uploaded documents are sent to the configured provider. Do not enable AI extraction for documents
  you may not share with that provider.

## Documentation

- [INSTRUCTION.md](INSTRUCTION.md) - setup, development, testing, deployment, operations
- [PROJECT_REVIEW.md](PROJECT_REVIEW.md) - audit results, known limitations, next steps
- [SECURITY.md](SECURITY.md) - security model and how to report issues
- [CHANGELOG.md](CHANGELOG.md)

## License

[MIT](LICENSE)
