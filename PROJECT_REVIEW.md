# InvoicePilot AI - Project Review

Review date: 2026-12-06 · Version 1.0.0

## Verdict

InvoicePilot AI is a complete, well-tested MVP. Core flows - upload, extraction, review, confirmation,
payments, analytics, exports, roles and tenant isolation - work and are covered by automated tests,
a browser walkthrough and a live smoke test against both a local production-mode server and the
Docker Compose stack.

**It is not "production-ready" for handling real company finances yet.** Passing tests show that the
behaviour I specified works; they do not show the app is secure against a determined attacker, that it
scales, or that AI extraction is accurate on real-world invoices. The limitations below need decisions
or work before real customer data goes in.

## How it was verified

| Check | Result |
|---|---|
| Backend tests (pytest, real PostgreSQL 17, all AI mocked) | **109 passed** |
| Frontend tests (Vitest + Testing Library) | **18 passed** |
| Ruff lint + format, mypy (app) | clean |
| ESLint, `tsc --noEmit`, production build | clean |
| Alembic upgrade → downgrade → upgrade, `alembic check` (models vs migrations) | clean, no drift |
| `pip-audit`, `npm audit` | 0 known vulnerabilities (2026-12-06) |
| Docker image build | OK (464 MB) |
| `docker compose up` + `scripts/smoke_test.py` (35 checks over http; 36 over https) | all passed |
| Local production-mode server + smoke test | all passed |
| Manual browser walkthrough (register → upload PDF → extracted values with confidence → confirm with warnings dialog → partial payment → dashboard, analytics, CSV/PDF exports) | worked |
| Real AI provider calls (Anthropic/OpenAI/Gemini) | **not run** - no paid calls were made. Request/response handling is tested against fakes built from the providers' documented formats only |
| Render deployment | not verified yet (needs the owner's Render sign-in) |

## Audit findings fixed in this review

| # | Area | Finding | Fix |
|---|---|---|---|
| 1 | Extraction queue | Retryable failures (rate limit, timeout, 5xx) were re-claimed immediately, so all attempts could be spent within seconds against a rate-limited provider. | Back-off of `EXTRACTION_RETRY_SECONDS` × attempt (default 60 s) before re-claiming; test added. |
| 2 | Payments | Invoices with a zero or negative total (credit notes) were shown as "unpaid" and later "overdue", and counted in overdue alerts. | They are now settled ("paid", nothing outstanding, never overdue); the reviewer must acknowledge a non-positive total; manual creation recomputes payment state; tests added. |
| 3 | Logging | Database connection errors could log `user:password@` from connection URLs. | Redaction pattern for URL credentials; test added. |
| 4 | Logging | Bearer tokens shorter than 20 characters were not redacted. | Minimum length lowered to 8; test added. |
| 5 | API | `PATCH /api/workspaces/{id}` required `name`, so changing only the currency or time zone failed. | Partial update model; only supplied fields change. |
| 6 | Uploads | A storage error during rollback cleanup could mask the original upload error. | Cleanup errors are suppressed explicitly; the original error is returned. |
| 7 | Hosting | `HEAD /` returned 404 (some uptime monitors use HEAD). | SPA fallback answers GET and HEAD; test covers deep links, static files, path traversal and API 404s. |
| 8 | Types | mypy errors on category lookups in analytics/reports/invoices. | Explicit annotations. |
| 9 | Encoding | NBSP and BOM characters in source were literal characters (fragile in editors). | Written as escapes. |

## Security review summary

See [SECURITY.md](SECURITY.md) for the full model. Highlights checked in this review:

- **Tenant isolation:** every workspace query goes through a scoped loader; cross-workspace IDs return
  404. Tests cover invoices, documents, payments, members and role escalation.
- **Auth:** Argon2id; 15-minute access token held only in memory; httpOnly `SameSite=Strict` refresh
  cookie limited to `/api/auth`, rotated on every use with reuse detection that revokes the family;
  custom header required on cookie-authenticated requests (CSRF); rate limits on login, registration,
  reset, uploads and exports; no user enumeration on login or password reset.
- **Uploads:** allow-list + magic bytes + declared type must agree; active PDF content
  (JavaScript, Launch, EmbeddedFile, RichMedia, XFA, SubmitForm, ImportData; `#xx`-encoded names decoded) and
  encrypted PDFs rejected; page, pixel and size limits; files never executed or served from a public
  path; downloads are `attachment` (preview: `sandbox` CSP), `nosniff`.
- **AI output** is untrusted: strict schema validation, values re-parsed (dates, Decimal amounts,
  ISO currency), confidence clamped. The model is told to ignore instructions inside documents;
  even if a document manipulates it, output can only fill draft fields that a person must review.
- **Secrets:** none in the repository; keys only from the environment; never returned by the API;
  logs pass through a redaction filter. Production refuses to start with the development JWT secret.
- **Headers:** CSP (`script-src 'self'`), `X-Frame-Options: DENY`, `nosniff`, Referrer-Policy,
  Permissions-Policy, HSTS in production, `Cache-Control: no-store` on the API.

## Known limitations

**Security and accounts**
1. No two-factor authentication, SSO or email verification at registration.
2. Rate limits are in memory per process; several web processes need a shared limiter.
3. Adding a member by email tells an admin whether that email has an account (there are no invitation
   emails yet).
4. Malware scanning is a ClamAV integration point; the Render Blueprint runs without it
   (`MALWARE_SCANNER=none`). Uploads are validated, not virus-scanned, unless you run clamd.
5. The audit log is append-only by convention, not tamper-evident.
6. No external penetration test has been done.

**Extraction**
7. Real AI extraction has not been measured on a corpus of real invoices; model confidence values are
   self-reported by the model and are only a hint. The review step is the safeguard.
8. Without an AI key, scanned PDFs and photos cannot be read (no local OCR engine).
9. One tax amount per invoice; no per-line VAT rates, withholding taxes or reverse-charge handling.

**Data and hosting**
10. The free Render database expires after 30 days, has no backups and holds 1 GB *including
    documents*. Do not keep real data there without upgrading or using an external database.
11. Storing documents in PostgreSQL is simple and durable but not ideal for large volumes; use
    `STORAGE_BACKEND=s3` with a private bucket.
12. The free web service sleeps when idle; queued extractions resume when it wakes.
13. No currency conversion (by design - totals are per currency).
14. No accounting-system integration (Xero, QuickBooks), e-invoicing (UBL/Peppol) or bank feeds.
15. No bulk export of original documents or full GDPR data export (account and workspace deletion
    are implemented).

**Quality**
16. No automated browser (end-to-end) tests; the browser flow was checked manually.
17. No load or performance testing; the charts bundle is about 140 kB gzipped.

## Recommended next steps

1. Deploy to Render with the Blueprint and run `scripts/smoke_test.py` against the live URL.
2. Decide on long-term data storage (paid Render database or Neon/Supabase, plus S3 for documents) and
   automated backups before adding real invoices.
3. Run a small, paid, opt-in accuracy check of AI extraction on a set of sample invoices you own, and
   tune `LOW_CONFIDENCE_THRESHOLD`.
4. Add TOTP two-factor authentication and email verification.
5. Add Playwright end-to-end tests for the upload → review → confirm → pay flow to CI.
6. Run ClamAV (or a hosted scanning API) wherever uploads come from untrusted users.
7. Invitations by email, per-line tax rates, accounting-system export formats.
