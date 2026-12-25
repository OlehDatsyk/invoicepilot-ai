# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [1.0.1] - 2026-12-25

### Security
- Require `pypdf>=7.2,<8`: pypdf before 7.2.0 could use excessive memory while parsing a crafted PDF's
  CMaps (CVE-2026-150312).

### Changed
- CI: `pip-audit` ignores only GHSA-rr9w-vmjp-9cg9 (Pillow 13.0.0, `ImageMath` division crash; no fixed
  release yet, and the project does not use `ImageMath`). Remove the flag once Pillow ships a fix.

### Fixed
- `Start App.bat` wrote the generated `.env` as one line (PowerShell operator precedence), so
  `POSTGRES_PASSWORD` was not set and the database used the default password. Each value is now on its
  own line, and the script prints a note with regeneration steps when it finds an old one-line `.env`.

## [1.0.0] - 2026-12-06

First public release.

### Added
- Invoice management: dashboard, searchable/filterable/sortable invoice list, manual entry and drafts,
  line items, categories, supplier details, duplicate detection with dismissable warnings.
- Document upload (PDF, PNG, JPG) with layered validation, private storage (PostgreSQL, local volume or
  private S3) and authenticated downloads/previews.
- Extraction queue in PostgreSQL with an embedded or standalone worker; Anthropic, OpenAI and Gemini
  providers plus a free local PDF text reader; per-field source and confidence; review step with
  required fields and acknowledged warnings; daily AI cap per workspace.
- Payments: partial payments, mark as paid, overpayment protection, status and overdue calculation in
  the workspace time zone; exact Decimal money handling per currency.
- Analytics per currency (monthly, suppliers, categories, tax), CSV exports and a PDF report.
- Accounts, multiple workspaces, owner/admin/editor/viewer roles, audit log, password reset.
- Docker image, Docker Compose, one-click start scripts for Windows and macOS, GitHub Actions CI,
  Render Blueprints (Render PostgreSQL or an external database), live smoke-test script.

### Fixed during the pre-release audit
- Retryable extraction failures now back off instead of being retried immediately.
- Zero/negative-total invoices (credit notes) are treated as settled, never overdue, and must be
  acknowledged during review.
- Credentials inside connection URLs and short bearer tokens are redacted from logs.
- Workspace settings can be updated partially (e.g. only the time zone).
- `HEAD /` is answered by the SPA fallback.
