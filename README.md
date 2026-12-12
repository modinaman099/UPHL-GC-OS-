# Fit-out firm management software

One web app that runs an interior fit-out firm from finding a tender to client care after handoff.
Built with Django 5.2, PostgreSQL, MinIO (S3-compatible file storage), Bootstrap 5 and HTMX. No AI features.
BLUEPRINT.md is the original brief (it is actually a PDF file).

## Setup (local)

Needs Python 3.13 (via [uv](https://docs.astral.sh/uv/)), PostgreSQL and MinIO. Previews also need LibreOffice
(Word / PowerPoint / old Excel, and the handoff PDF) and LibreDWG (DWG drawings).

```bash
brew install minio libredwg && brew install --cask libreoffice   # once
brew services start minio                # file storage on http://127.0.0.1:9000 (minioadmin/minioadmin)
uv sync                                  # Python dependencies into .venv
createdb fitout                          # once
uv run python manage.py migrate
uv run python manage.py setup_storage    # creates the file bucket
uv run python manage.py runserver        # http://127.0.0.1:8000
uv run python manage.py run_worker       # second terminal, keep running: previews, recurring tasks, overdue flags
uv run python manage.py test             # 90 tests (file tests skip if MinIO is off)
```

Settings come from environment variables: database `PGDATABASE` (default `fitout`), `PGUSER`, `PGPASSWORD`,
`PGHOST`, `PGPORT`; storage `S3_ENDPOINT_URL`, `S3_PUBLIC_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`,
`S3_SECRET_KEY`; plus `SECRET_KEY`, `DEBUG=0` and `ALLOWED_HOSTS` before anyone else uses it.

Browsers upload and download **directly** from storage, so `S3_PUBLIC_ENDPOINT_URL` must be reachable by the
browser. To test from a phone on the same Wi-Fi: set it to `http://<your Mac's IP>:9000`, add the IP to
`ALLOWED_HOSTS`, and run `runserver 0.0.0.0:8000`.

The system starts **empty**. The first visit to http://127.0.0.1:8000 opens a one-time setup page: firm name and the
admin's name, username and password. After that, the admin adds everyone else (Employees page) and types each
person's password for them; people can change it themselves later. There is no demo data and no seed command.
Fake data for the automated tests lives in `core/testdata.py` and is only loaded into the temporary test database.

To start over (wipes everything): `dropdb fitout && createdb fitout && uv run python manage.py migrate`.


## What is built, by phase

| Phase | What it does |
|---|---|
| A. Foundation | Firm settings (GSTIN check digit, PAN), login, several roles per person with one dashboard section per role, per-project assignment, employees and login requests, activity log, dashboard alerts, ₹ lakh/crore and DD/MM/YYYY |
| B. Files | Direct-to-storage resumable multi-file uploads (up to 2 GB; CAD and CorelDRAW included), versions that never overwrite, permissions inherited from the record, 15-minute links, previews: images, video, PDF, Excel/CSV table, Word→PDF, DXF/DWG drawing |
| C. Tenders | Tender form with Indian fields, send for review, bid officer approve/reject (creates the project), document vault (admin + bid officer only, word search, expiry warnings), filing checklist that blocks submission until every required document is linked and ticked, LOA upload → won |
| D. Design & procurement | Drawings by architect/designer, list of quantity with Excel import, firm-wide vendor database, quotes (online / past order / vendor), side-by-side comparison on landed cost, past prices from other projects, BOQ from chosen prices with markup, approval by PM/admin (never by the submitter), Excel export |
| E. After the award | Purchase orders pre-filled from the approved BOQ, vendor bills with HSN/SAC and CGST+SGST or IGST by place of supply, verify → payment request → part/full payment with proof, client payments, transactions ledger, material requests (broken/extra) |
| F. Execution | Work phases A, B, C from templates with targets and progress, delivery schedule, material received with proof photos (updates the order), site updates for on-site managers, recurring tasks from editable templates, overdue tasks flagged to the admin and PM |
| G. Handoff & care | Handoff report built from the records (team and dates, purchases by vendor, vendors found, phases, deliveries, files, snags), notes → verification → approval → final PDF, weekly payment-confirmation task with proof, warranty/maintenance/change items, close project |
| H. Snags & Request Work | Snags raised by admin (any project) or PM (own project) to team members only; raised → acknowledged → in progress → fixed (proof) → verified → closed with history and comments; Request Work per role and phase; provider login fenced to its own requests |
| I. Reports & export | 9 reports with project/date filters and Excel export, full data export (Excel per module in a zip), demo data, this README |

## How access works

- A person holds one or more roles. On each project they act only in the roles they are assigned there.
- A person sees a project only while assigned to it; the admin sees all. Rules live in `core/perms.py`,
  `core/workflow.py` and each module's `rules.py`.
- Files inherit permissions from their record (`files/registry.py`). The vault is admin + bid officer only.
- Provider logins are fenced by `core.middleware.ProviderFenceMiddleware` to `/provider/`, their files and alerts.
- Every change is in the activity log. Notifications are in the dashboard only (no email/WhatsApp, by design).

## Settings that are data, not code (Settings menu, admin)

Custom form fields (tender, vendor, material item) · task templates · work phase templates · tender document
checklists · tender search criteria · Request Work services · service providers and their logins.

## Not finished / known limits

- **Hosting, HTTPS, backups and the multi-firm setup** are out of scope for now, by decision.
- Roles are fixed in code (who holds them is data). Adding a new role needs a code change.
- Past-price matching compares the words in item descriptions; differently worded items are missed.
- CAD previews: 2D, zoom and drag only, no layer switching. Very new DWG versions may not convert (download still works).
- The preview converter runs on the same machine as the app, in a separate process with a 3-minute limit, not in an isolated container.
- No PDF for purchase orders or client invoices; client payments are records of amounts, not tax invoices or GST returns.
- The full data export from the browser lists file storage keys; `manage.py export_data out.zip --with-files` adds the files.
- The background worker must be running for previews, recurring tasks and overdue flags. There is no on-screen warning yet if it stops.
- Bootstrap, icons, the Inter font, HTMX and the Uppy uploader load from CDNs, so the browser needs internet access.
- Not tested in a real phone browser or with a real 1 GB+ video over mobile data.

## Positions and access (update)

- **Positions** (Admin › Positions and access) replace fixed roles. Each one has:
  - a scope: all projects, assigned projects only, or own work only
  - a dashboard it opens to
  - view / create / edit / approve ticks for 12 areas

  The Admin position is fixed. There must always be one active admin. A position that still has people in it can only be deactivated after moving them.
- **Two layers of access, both on the server:**
  - `core.middleware.PermissionMiddleware` checks the ticks for every URL. The URL-to-area map is in `core/access.py`.
  - Each view then applies its workflow rule, e.g. only the project's PM approves its BOQ.
- **Employees** (Areas › All employees):
  - The admin gives positions and creates, disables or re-enables logins. Logins are never deleted.
  - Managers add team members without logins and send login requests to the admin.
  - On-site staff never get logins.
- **Passwords:** the admin types the password when creating a login or setting a new one (6+ characters, no temporary passwords, no forced change, no two-step login). A disabled login is cut off on its next click. There is no idle sign-out.
- **Login history** is shown on each person's page.
- **CorelDRAW (.cdr)** files upload, version and download like any file; they have no preview.
- **Access log** (Admin › Access log) records every position change, login created or disabled, and password reset.
- **Admin area tabs** (Overview plus 12 areas) are view only. They read the same tables as the role screens.

## Tasks and automatic handoff

- **Assign a task** (project › Tasks › + Assign task): the admin and the project's PM give a task to anyone on the project team, with a due date and optional files. The person gets an alert, the assigner is told when it is done, and a late task is flagged to the admin and the assigner. The assigner or admin can cancel it.
- **Handoff:** `execution/handoff.py` looks at each project's real records and makes a task for whoever is up next. It closes the task by itself when the step is finished, so nobody presses a "done" button. The chain:
  - tender sent for review → bid officer reviews → approved → admin picks the project team
  - architect and interior designer issue drawings → estimator builds the material list → procurement prices and sends the BOQ → PM approves
  - procurement places orders; PM sets up the work phases
  - when all work phases are done → execution manager reports the handoff → client care verifies → PM approves
  - vendor bills, payment requests and material requests go to procurement and finance in turn
  - tender filing and the tender result go to the bid officer
- If nobody holds a role on a project, the step goes to the admin so it never stalls silently. It runs after every save of those records and again every 5 minutes in the worker (`handoff_sync`). `HANDOFF_DUE_DAYS` (default 2) sets how long a step may take before it is flagged.
- Everyone sees their work in **My tasks** (the sidebar shows the count). A next-step task opens the page where the work is done.
