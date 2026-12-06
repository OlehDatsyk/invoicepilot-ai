# Security

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Use GitHub's
[private vulnerability reporting](https://github.com/OlehDatsyk/invoicepilot-ai/security/advisories/new)
for this repository. Include steps to reproduce and the impact you expect. You will get an answer as
soon as possible; this is a personal project without a formal response time.

Never include real invoices, customer data or live API keys in a report - use synthetic examples.

## Supported versions

Only the latest release on `main` receives fixes.

## Security model

**Data isolation.** Every business table carries a `workspace_id`. API routes resolve the workspace
from the URL, check the caller's membership and role, and load rows through workspace-scoped queries.
IDs from another workspace return 404, never 403, so their existence is not revealed.

**Roles.** owner > admin > editor > viewer. Viewers are read-only; editors work with invoices and
payments; admins delete and manage editors/viewers; only owners manage admins, transfer ownership or
delete the workspace.

**Authentication.**
- Passwords: Argon2id, 10-200 characters using at least three of lowercase, uppercase, digits, symbols.
- Access token: JWT (HS256), 15 minutes, kept in browser memory only (not localStorage).
- Refresh token: random, stored hashed, httpOnly + `SameSite=Strict` + `Secure` (production) cookie
  scoped to `/api/auth`; rotated on every use; replaying an old token revokes the whole session family.
- CSRF: cookie-authenticated endpoints require the `X-IP-Client` header, which cross-site forms cannot
  send; CORS allows only the configured frontend origin.
- Rate limits on login (per IP and per email), registration, password reset, uploads, extraction,
  exports and member changes. Login and reset responses do not reveal whether an account exists.

**Uploaded documents.**
- Allowed: PDF, PNG, JPEG only. Extension, magic bytes and declared content type must agree.
- Rejected: PDFs with JavaScript, launch actions, embedded files, rich media, XFA, form submission or
  data import (also when names are `#xx`-encoded); encrypted PDFs; files over the size, page or pixel
  limits; truncated or malformed images.
- Optional ClamAV scan (`MALWARE_SCANNER=clamav`) that fails closed.
- Stored privately (PostgreSQL, a persistent volume or a private S3 bucket) under random keys - never
  in a public web directory and never behind public or pre-signed URLs.
- Served only to workspace members, as `attachment` or a sandboxed inline preview with
  `Content-Security-Policy: sandbox`, `X-Content-Type-Options: nosniff`.

**AI / OCR.**
- Provider keys come from environment variables only; they are never stored in the database, returned
  by the API, or logged (a redaction filter scrubs keys, tokens, passwords and URL credentials from
  every log line and from stored error messages).
- Documents are sent to the configured provider over HTTPS. Choose a provider whose data terms suit
  your documents, or leave AI disabled.
- Model output is untrusted input: it is validated against a strict schema, every value is re-parsed
  (dates, Decimal amounts, ISO 4217 currencies), lengths are capped, and it can only fill draft fields
  that a person reviews before confirmation. The system prompt tells the model to treat document text
  as data and ignore instructions in it; this lowers the risk of prompt injection but cannot rule it
  out, which is why nothing extracted takes effect without human review.
- Tests never call real providers.

**HTTP.** CSP `default-src 'self'` without inline scripts, `X-Frame-Options: DENY`, `nosniff`,
`Referrer-Policy`, `Permissions-Policy`, HSTS in production, `Cache-Control: no-store` for the API,
request size limits, generic 500 responses with a request ID (no stack traces).

**Secrets in the repository.** None. `.env` files, uploads, local databases and generated data are
git-ignored. Production refuses to start with the development JWT secret.

## Known gaps

See [PROJECT_REVIEW.md](PROJECT_REVIEW.md#known-limitations): no 2FA/SSO, in-memory rate limits,
no default malware scanning on the free deployment, no external penetration test.
