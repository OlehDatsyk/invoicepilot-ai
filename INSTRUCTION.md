# InvoicePilot AI - Instructions

1. [Run it with Docker (recommended)](#run-it-with-docker-recommended)
2. [Local development](#local-development)
3. [Tests and checks](#tests-and-checks)
4. [Using the app](#using-the-app)
5. [Enabling AI extraction](#enabling-ai-extraction)
6. [Document storage](#document-storage)
7. [Deploy to Render](#deploy-to-render)
8. [Operations](#operations)
9. [Troubleshooting](#troubleshooting)

## Run it with Docker (recommended)

Requirements: [Docker Desktop](https://www.docker.com/products/docker-desktop/).

- **Windows:** double-click `Start App.bat`.
- **macOS:** double-click `Start App (Mac).command` (first time: right-click → Open, because the file
  is not signed).

The script creates `.env` with random `JWT_SECRET_KEY` and `POSTGRES_PASSWORD` (only if `.env` does
not exist), runs `docker compose up -d --build`, waits until `/api/health/ready` answers and opens
<http://localhost:8096>. Register an account; the first account creates its own workspace.

```bash
docker compose logs -f app        # logs
docker compose down               # stop (data is kept in the "pgdata" volume)
docker compose down -v            # stop and DELETE all data, including uploaded invoices
docker compose --profile worker up -d   # optional: separate extraction worker process
```

Change the port with `IP_PORT=8099` in `.env`. Add AI keys to `.env` (see below) and run
`docker compose up -d` again.

## Local development

Requirements: Python 3.12+, Node.js 22+, PostgreSQL 14+ (Docker is the easiest way to get it).

```bash
# 1. PostgreSQL on 127.0.0.1:5462 (matches the defaults in .env.example and the tests)
docker run -d --name invoicepilot-db -e POSTGRES_USER=invoicepilot -e POSTGRES_PASSWORD=invoicepilot \
  -e POSTGRES_DB=invoicepilot -p 127.0.0.1:5462:5432 postgres:17-alpine

# 2. Backend (http://localhost:8000, API docs at /api/docs in development)
cd backend
python -m venv .venv
.venv/Scripts/activate            # Windows (Git Bash: source .venv/Scripts/activate)
# source .venv/bin/activate       # macOS / Linux
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:get_app --factory --reload

# 3. Frontend (http://localhost:5173, proxies /api to port 8000)
cd frontend
npm ci
npm run dev
```

Configuration is read from environment variables and from `.env` in the project root or `backend/`.
Copy `.env.example` to `.env`; for development the defaults work without changes.

To serve the built frontend from the API (as in production): `npm run build` in `frontend/`, then
start the backend with `FRONTEND_DIST=../frontend/dist`.

Without SMTP, password-reset links are written to the server log in development only (never in
production, and never in an HTTP response).

## Tests and checks

The backend tests use a real PostgreSQL database named `invoicepilot_test` (created automatically,
dropped and re-migrated on every run). Point them elsewhere with `TEST_DATABASE_URL`.

**No test calls a paid API.** The Anthropic SDK client is replaced by a scripted fake that also fails
the test if a real client would be created, and OpenAI/Gemini requests go through
`httpx.MockTransport`. AI keys in the tests are dummy strings.

```bash
cd backend
pytest                                   # 109 tests
ruff check . && ruff format --check .    # lint + format
mypy app                                 # types
alembic upgrade head && alembic downgrade base && alembic upgrade head   # migrations both ways
pip-audit --skip-editable                # known vulnerabilities in dependencies

cd ../frontend
npm run lint && npm run typecheck && npm test && npm run build
npm audit --omit=dev
```

GitHub Actions (`.github/workflows/ci.yml`) runs all of this, plus a Docker image build, on every
push and pull request.

**Live smoke test** (synthetic data only; creates and then deletes two throwaway accounts):

```bash
cd backend
python scripts/smoke_test.py https://your-deployment.example.com
```

It never triggers a paid AI call: if the server has an AI key, its test upload is sent with
`extract=false`.

## Using the app

1. **Register.** You get a workspace with your chosen main currency and default categories.
2. **Upload** PDFs or images (Upload page), or **add an invoice manually**.
3. Uploaded invoices land in the **Review queue**. Open one: the document is on the left, the
   pre-filled form on the right. Badges show where each value came from and how confident the
   extractor was. Fix anything that is wrong - your edits are kept even if you re-run extraction.
4. **Confirm.** Missing supplier, date, currency or total blocks confirmation. Low-confidence,
   unverified or inconsistent values open a checklist you must acknowledge.
5. **Record payments** (partial payments allowed) or "Mark fully paid today". Overdue status uses the
   workspace's time zone (Settings → Workspace).
6. **Analytics** and **Reports & exports** use confirmed invoices only, per currency.
7. **Settings**: rename the workspace, set currency/time zone, manage members and roles (the person
   must register first), categories, extraction status and the activity log.

| Role | Can |
|---|---|
| viewer | read invoices, documents, analytics, exports |
| editor | + upload, create, edit, confirm and reopen invoices, record payments, add and rename categories |
| admin | + delete invoices, payments, documents and categories; workspace settings; add, change and remove editors and viewers |
| owner | + manage admins, delete the workspace, transfer ownership |

## Enabling AI extraction

Set **one** of these (environment variable, `.env`, or Render → Environment):

| Variable | Default model | Reads |
|---|---|---|
| `ANTHROPIC_API_KEY` | `claude-opus-5-5` (`ANTHROPIC_MODEL`) | PDFs and images |
| `OPENAI_API_KEY` | `gpt-4.1-mini` (`OPENAI_MODEL`) | PDFs and images |
| `GEMINI_API_KEY` | `gemini-2.5-flash` (`GEMINI_MODEL`) | PDFs and images |

With `EXTRACTION_PROVIDER=auto` the first configured key wins in that order; set
`EXTRACTION_PROVIDER=openai` (etc.) to choose. Settings → Extraction shows what is active - keys are
never shown or returned by the API.

**Costs** are billed by the provider. Limits: `AI_DAILY_EXTRACTIONS_PER_WORKSPACE` (default 50 per 24
h), `AI_MAX_PAGES` (10), images are downscaled before sending, `AI_MAX_OUTPUT_TOKENS` (8000).
Retryable failures (rate limits, timeouts, 5xx) are retried up to `EXTRACTION_MAX_ATTEMPTS` (3) with a
`EXTRACTION_RETRY_SECONDS` (60 s × attempt) pause.

With Anthropic, `ANTHROPIC_REFUSAL_FALLBACK=true` (default) asks the API to retry a declined request on
a fallback model, which may be billed at that model's price. Set `false` to disable.

**Privacy:** the document is sent to the provider. Check the provider's data-retention terms before
using AI extraction for confidential documents. Model output is treated as untrusted: it is
re-validated, never executed, and the model is told to ignore instructions written inside a
document. Extracted values only become final after a person confirms them.

## Document storage

Uploaded invoices are private. They are only downloadable through authenticated, workspace-scoped API
endpoints, with `Content-Disposition: attachment` (or a sandboxed inline preview), `nosniff` and a
restrictive CSP. There are no public or pre-signed URLs.

| `STORAGE_BACKEND` | Where | Use when |
|---|---|---|
| `database` (default) | PostgreSQL `document_blobs` table | Hosts with ephemeral disks (Render), small/medium volumes |
| `local` | `LOCAL_STORAGE_DIR` | A server with a **persistent** volume. Never on Render's normal disk |
| `s3` | A **private** S3-compatible bucket (`S3_BUCKET`, `S3_REGION`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`) | Larger volumes; AWS S3, Cloudflare R2, Backblaze B2, MinIO |

For S3: block all public access on the bucket, give the key access to that bucket only
(`s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`), and enable server-side encryption. Changing the
backend later does not move existing files: each document remembers where it was stored.

## Deploy to Render

The Blueprint uses **free** plans only: one Docker web service + one free PostgreSQL.

1. Push this repository to GitHub (already done for `OlehDatsyk/invoicepilot-ai` if you followed
   this project's setup).
2. Sign in at <https://dashboard.render.com>.
3. **New → Blueprint**, connect GitHub and select the `invoicepilot-ai` repository.
4. Render reads `render.yaml` and shows **invoicepilot-ai** (web, free) and **invoicepilot-db**
   (PostgreSQL, free). It asks for the `sync: false` values: leave the AI keys and SMTP values
   **empty** for a free deployment, or paste a key to enable AI extraction (billed by the provider).
5. Click **Apply**. The first build takes ~5-10 minutes. Migrations run automatically on start.
6. Open the service URL (`https://invoicepilot-ai-xxxx.onrender.com`), register, and run the smoke test
   from your machine: `python backend/scripts/smoke_test.py https://<your-url>`.

**If your account already has a free database** (Render allows one): create a free PostgreSQL at
[Neon](https://neon.tech) or [Supabase](https://supabase.com), copy its connection string (with
`sslmode=require`), then **New → Blueprint → Blueprint Path: `render-external-db.yaml`** and paste it as
`DATABASE_URL`.

**Free-tier facts** (check <https://render.com/docs/free> for current terms):
- The service sleeps after 15 minutes idle; the next request takes about a minute.
- The free Render database **expires 30 days after creation** (then a grace period before deletion) and
  holds 1 GB including documents. Upgrade it, or use an external database, before keeping real data.
- Render's container disk is ephemeral; this is why documents are stored in PostgreSQL.

**Updating:** pushes to `main` redeploy automatically (`autoDeploy: true`). Migrations are additive
and run before the new version starts; deployments never drop data.

## Operations

- **Health:** `GET /api/health` (liveness), `GET /api/health/ready` (database, migration, queue size,
  provider, storage - no secrets).
- **Logs** pass through a redaction filter that removes API keys, bearer tokens, passwords and
  connection-string credentials.
- **Backups:** back up PostgreSQL (`pg_dump`). With `STORAGE_BACKEND=database` that includes every
  document; with `s3`, back up the bucket too.
- **Worker:** with `EMBEDDED_WORKER=true` the web process runs the queue. For more throughput run
  `python -m app.worker` (Docker: `/app/start.sh worker`) as separate processes and set
  `EMBEDDED_WORKER=false` on the web service. Claims use `FOR UPDATE SKIP LOCKED`, so several workers
  are safe. Stuck jobs are re-queued after `EXTRACTION_STALE_MINUTES`.
- **Rate limits** are kept in memory per process (login, registration, password reset, uploads,
  exports). Behind several web processes, put a shared limiter (e.g. at the proxy) in front.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `JWT_SECRET_KEY must be set...` at start | Production needs a random secret of 32+ characters |
| Logged out on every refresh over plain http | Set `COOKIE_SECURE=false` for local http-only setups (never in production) |
| Uploads stay "Queued" | Is a worker running (`EMBEDDED_WORKER=true` or `python -m app.worker`)? Check `/api/health/ready` |
| "No AI provider is configured" | Expected without keys: digital PDFs use the local reader; scans need manual entry or a key |
| Scanned PDF extracts nothing | The local reader needs a text layer; enable an AI provider or enter the values manually |
| `411 Content-Length required` | Some proxies strip it on uploads; send uploads with a known length |
| Tests cannot connect | Start PostgreSQL on port 5462 or set `TEST_DATABASE_URL` |
