# Hospivexa — Multi-Hospital WhatsApp Communication Platform

A multi-hospital SaaS platform for hospital administrators and staff to manage hospital onboarding, patient communication contacts, consent/opt-out preferences, reusable patient segments, WhatsApp templates, approval-gated campaigns, durable MySQL message dispatch, delivery tracking, and analytics through the **official Meta WhatsApp Business Cloud API**.

> **Scope & Compliance Notice**: Hospivexa is a patient communication management platform — not a diagnostic or EHR system. All `1.0-draft` legal documents (Terms of Service, Privacy Policy, and Hospital Responsibility Policy) **must be reviewed by an Indian legal professional before any public production launch**. Passing automated tests does not constitute production readiness or legal compliance.

---

## 1. System Architecture

```text
React + Vite SPA  ──HTTPS──▶  Nginx / Reverse Proxy  ──▶  Flask WSGI (gunicorn / waitress)
                                                                 │
                                        ┌────────────────────────┼────────────────────────┐
                                        ▼                        ▼                        ▼
                               MySQL 8.0 Database      Private Document Storage    Meta WhatsApp Cloud API
                         (22+ tables, migrations 001–006)  (outside web root)      (real in PROD / simulated in DEMO)
                                        ▲
                                        │  FOR UPDATE SKIP LOCKED
                              backend/worker.py (supervised dispatch worker)
```

### Environment Separation

| Environment | `APP_ENV` | Database | WhatsApp Dispatch | Debug | Notes |
| --- | --- | --- | --- | --- | --- |
| Development | `development` | `hospital_campaign` | Real if configured (fail-closed) | Local only | Uses `backend/.env` |
| College Demo | `demo` | `hospital_campaign_demo` | **Simulated only** (`simulated` status) | `false` | Startup guard blocks non-`_demo` DBs; visible **DEMO MODE** banner |
| Production | `production` | Separate prod DB (e.g. `hospital_campaign_prod`) | Real per-hospital encrypted WABA | **Forced `false`** | Rejects `_demo`/`_test` DBs, weak secrets, simulated mode, and unsigned webhooks |

Select an env file cleanly using `ENV_FILE` (for example `ENV_FILE=.env.demo` or `ENV_FILE=/etc/hospivexa/.env.production`).

### Roles & Tenant Isolation

- **Platform Admin (`super_admin`, `hospital_id = NULL`)**: Reviews hospital profiles and uploaded documents, approves/rejects/requests info/suspends hospitals. Blocked (`403`) from hospital patient, template, campaign, analytics, and message-log endpoints.
- **Hospital Admin (`admin`)**: Full access within their own verified hospital, including staff management, encrypted WhatsApp setup, and campaign approval.
- **Campaign Manager (`campaign_manager`)**: Manages patients, tags, segments, templates, and draft campaigns within their own hospital.
- **Staff / Viewer (`staff`)**: Read-only access within their own hospital.

`hospital_id` is always resolved server-side from the authenticated database user record.

---

## 2. Windows Local Installation

### Prerequisites
- Python 3.12+
- Node.js 20+ and npm
- MySQL 8.0+ (required for `FOR UPDATE SKIP LOCKED` dispatch locking)

### Install Backend & Frontend Dependencies

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
python -m venv venv
.\venv\Scripts\pip.exe install -r requirements.txt

cd D:\Hospital-WhatsApp-Campaign\frontend
npm install
```

### Local Development Config (`backend/.env`)

```powershell
Copy-Item D:\Hospital-WhatsApp-Campaign\backend\.env.example D:\Hospital-WhatsApp-Campaign\backend\.env
```

Edit `backend/.env` with your local MySQL credentials, then run migrations:

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe test_db.py
.\venv\Scripts\python.exe -m database.migrate
```

Run dev servers:

```powershell
# Terminal 1 — Backend (http://127.0.0.1:5000)
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe app.py

# Terminal 2 — Frontend (http://127.0.0.1:5173)
cd D:\Hospital-WhatsApp-Campaign\frontend
npm run dev
```

---

## 3. College Demonstration Setup (Safe Simulated Mode)

The demo environment uses an isolated **`hospital_campaign_demo`** database and **`SIMULATED_WHATSAPP_DISPATCH=true`**, so **Meta's real API is never called** and simulated messages are recorded strictly as `simulated` (never `sent` or `delivered`).

### Step 1 — Create Demo Environment File

```powershell
Copy-Item D:\Hospital-WhatsApp-Campaign\backend\.env.demo.example D:\Hospital-WhatsApp-Campaign\backend\.env.demo
```

Generate two random keys and a Fernet key, and paste them into `backend/.env.demo` along with your local `DB_USER` / `DB_PASSWORD`:

```powershell
.\backend\venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
.\backend\venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### Step 2 — Seed the Isolated Demo Database (Idempotent)

Creates `hospital_campaign_demo`, applies migrations `001–006`, and seeds fictional hospitals, users, patients, tags, segments, templates, and sample campaigns (refuses to run against non-`_demo` DB names):

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe -m database.seed_demo
```

### Step 3 — Start Demo Backend, Worker & Frontend

```powershell
# Terminal 1 — Demo Flask API (http://127.0.0.1:5000)
cd D:\Hospital-WhatsApp-Campaign\backend
$env:ENV_FILE=".env.demo"
.\venv\Scripts\python.exe app.py

# Terminal 2 — Optional Standalone Demo Worker (if ENABLE_EMBEDDED_SCHEDULER=false)
cd D:\Hospital-WhatsApp-Campaign\backend
$env:ENV_FILE=".env.demo"
.\venv\Scripts\python.exe worker.py

# Terminal 3 — Frontend UI (http://127.0.0.1:5173)
cd D:\Hospital-WhatsApp-Campaign\frontend
npm run dev
```

### Suggested Live Demo Walkthrough
1. Open `http://127.0.0.1:5173` — confirm the **DEMO ENVIRONMENT** banner appears.
2. Sign in as **Hospital A Admin** (`admin@aarogyacare.demo`) → show **Overview**, **Patient Contacts** (opted-in, pending, opted-out + audit history), **Tags & Segments**, and **Message Templates**.
3. Open **Campaigns** → preview `"Winter Senior Health Camp (Ready to Approve)"` → **Approve** → **Send** (runs simulated dispatch; skipped opt-out patient stays excluded, eligible patients record `simulated`, never `delivered`).
4. Open **Delivery Logs** and **Analytics & Reports** → show `simulated_send` logs (`DEMO MODE` badge, zero real Meta calls).
5. Sign out, sign in as **Hospital B Admin** (`admin@sevahospital.demo`) → confirm strict tenant isolation (Hospital A's patients, campaigns, and logs are invisible).
6. Sign out, sign in as **Platform Admin** (`platform@hospivexa.demo`) → review verified hospital profiles and confirm `super_admin` does not see patient records.

---

## 4. Demo Login Accounts (Fictional Only)

Default local demo password (override via `DEMO_SEED_PASSWORD` before seeding): **`DemoPass@2026!`**

| Role | Hospital | Email | Purpose |
| --- | --- | --- | --- |
| Platform Admin (`super_admin`) | Platform-wide | `platform@hospivexa.demo` | Hospital verification & governance |
| Hospital Admin (`admin`) | Aarogya Care General Hospital (DEMO) | `admin@aarogyacare.demo` | Full Hospital A access + campaign approval |
| Campaign Manager (`campaign_manager`) | Aarogya Care General Hospital (DEMO) | `campaigns@aarogyacare.demo` | Patients, segments, templates & draft campaigns |
| Staff / Viewer (`staff`) | Aarogya Care General Hospital (DEMO) | `staff@aarogyacare.demo` | Read-only Hospital A view |
| Hospital Admin (`admin`) | Seva Multispeciality Hospital (DEMO) | `admin@sevahospital.demo` | Tenant isolation check (Hospital B) |
| Staff / Viewer (`staff`) | Seva Multispeciality Hospital (DEMO) | `staff@sevahospital.demo` | Read-only Hospital B view |

---

## 5. Production Environment Variables

Template: `backend/.env.production.example` (variable names & safe placeholders only — **never commit `.env.production`**).

Required production settings (startup fails fast if missing or weak):
- `APP_ENV=production`, `FLASK_ENV=production`, `FLASK_DEBUG=false`
- `SIMULATED_WHATSAPP_DISPATCH=false`, `ALLOW_UNSIGNED_WEBHOOKS=false`, `ENABLE_EMBEDDED_SCHEDULER=false`
- `DB_NAME` (must NOT end with `_demo` or `_test`), least-privilege `DB_USER`, strong `DB_PASSWORD`
- `SECRET_KEY` and `JWT_SECRET_KEY` (each >= 32 random chars, and **must differ**)
- `CREDENTIALS_ENCRYPTION_KEY` (persistent Fernet key — store backup in a secrets manager)
- `CORS_ORIGINS` and `APP_BASE_URL` (exact HTTPS origin(s); no `*` and no `localhost`)
- `PRIVATE_STORAGE_DIR` (durable directory outside `frontend/dist`, mode `700`)
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS=true`

---

## 6. Production MySQL Setup & Migration

Create a dedicated database and **least-privilege** application account (never run the app as `root`):

```sql
CREATE DATABASE hospital_campaign_prod
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE USER 'hospivexa_app'@'localhost' IDENTIFIED BY 'REPLACE_WITH_STRONG_PASSWORD';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES
  ON hospital_campaign_prod.* TO 'hospivexa_app'@'localhost';
FLUSH PRIVILEGES;
```

Run idempotent migrations (`001–006`):

```bash
cd /opt/hospivexa/backend
ENV_FILE=/etc/hospivexa/.env.production ./venv/bin/python -m database.migrate
```

*(Note: After initial migration in strict production, you may tighten `hospivexa_app` to DML-only privileges `SELECT, INSERT, UPDATE, DELETE` and use a separate migration user for future schema upgrades.)*

---

## 7. Frontend Deployment (Production Vite Build)

Copy `frontend/.env.production.example` to `frontend/.env.production` and set `VITE_API_BASE_URL` (leave empty if Nginx serves both the SPA and `/api` on the same domain, or set to `https://api.your-domain.com` — **no `localhost`!**):

```bash
cd /opt/hospivexa/frontend
npm ci
npm run build
```

Serve `frontend/dist` via Nginx (see `deploy/nginx.hospivexa.conf.example`) with SPA fallback so `/verify-email` and `/reset-password` resolve cleanly.

---

## 8. Backend Deployment (Gunicorn / Waitress)

Install production dependencies:

```bash
pip install -r backend/requirements-prod.txt
```

**Linux (Gunicorn via systemd):** use `deploy/hospivexa-web.service.example`:

```bash
ENV_FILE=/etc/hospivexa/.env.production \
  gunicorn -w 2 -b 127.0.0.1:5000 --timeout 60 wsgi:app
```

**Windows Server (Waitress):**

```powershell
$env:ENV_FILE="C:\hospivexa\.env.production"
.\venv\Scripts\waitress-serve.exe --listen=127.0.0.1:5000 wsgi:app
```

`wsgi.py` disables the embedded scheduler thread so `backend/worker.py` is the single supervised dispatcher process.

---

## 9. Worker Deployment

Deploy `backend/worker.py` as a supervised process using `deploy/hospivexa-worker.service.example`:
- **Automatic restart:** `Restart=always`, `RestartSec=5`.
- **Graceful shutdown:** Handles `SIGINT` / `SIGTERM`, finishes the current tick, and exits cleanly (`TimeoutStopSec=30`).
- **Safe concurrency:** Uses MySQL `SELECT ... FOR UPDATE SKIP LOCKED` and stale-lock recovery (`DISPATCH_STALE_LOCK_SECONDS`), so restarting or scaling workers will not duplicate-send messages.

---

## 10. SMTP Email Configuration

Set `SMTP_HOST`, `SMTP_PORT` (`587` with `SMTP_USE_TLS=true`), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and `APP_BASE_URL` in your production env file.
- Email verification links route to `<APP_BASE_URL>/verify-email?token=...`.
- Password reset links route to `<APP_BASE_URL>/reset-password?token=...`.
- When SMTP is **not** configured, Hospivexa honestly returns HTTP `503` and never claims an email or OTP was sent.

---

## 11. Meta WhatsApp Business Cloud API Configuration

1. Create a Meta App in Meta for Developers with the **WhatsApp** product and link your hospital's WABA and phone number.
2. Generate a permanent **System User Access Token** (`whatsapp_business_messaging`, `whatsapp_business_management`).
3. Sign in as a verified Hospital Admin → open **WhatsApp Setup** → enter WABA ID, Phone Number ID, Access Token, App Secret, and Webhook Verify Token. Credentials are **Fernet-encrypted at rest** and never returned to the frontend.
4. Click **Validate Connection** (read-only Graph API check — sends zero messages).
5. In Meta's dashboard, set Webhook Callback URL to `https://app.your-domain.com/api/webhooks/whatsapp` (or hospital-pinned `/api/webhooks/whatsapp/<hospital_id>`) and subscribe to `messages`. Signature verification (`X-Hub-Signature-256` HMAC-SHA256) is **fail-closed**.

---

## 12. HTTPS & Domain Configuration

1. Point DNS `A`/`AAAA` record for `app.your-domain.com` to your server.
2. Copy `deploy/nginx.hospivexa.conf.example` to `/etc/nginx/sites-available/hospivexa`.
3. Provision TLS certificates with Certbot (`certbot --nginx -d app.your-domain.com`).
4. Verify HTTP redirects to HTTPS, HSTS is present, and `/health` returns `{"status":"healthy","database":"connected"}`.
5. Keep `PRIVATE_STORAGE_DIR` outside `/opt/hospivexa/frontend/dist` with `chown hospivexa:hospivexa` and `chmod 700`.

---

## 13. Backup & Restore Instructions

### Daily Backup (Encrypted Off-Host Recommended)

```bash
# 1. MySQL consistent snapshot
mysqldump --single-transaction --routines --triggers \
  -u backup_user -p hospital_campaign_prod | gzip > /backups/hospivexa_$(date +%F).sql.gz

# 2. Private hospital documents (keep aligned with DB snapshot)
tar -czf /backups/hospivexa_docs_$(date +%F).tar.gz -C /var/lib/hospivexa private_storage
```

Back up **`CREDENTIALS_ENCRYPTION_KEY`** separately in a dedicated secrets manager — without it, encrypted WhatsApp credentials cannot be decrypted after a restore.

### Restore Procedure

```bash
gunzip -c /backups/hospivexa_YYYY-MM-DD.sql.gz | mysql -u root -p hospital_campaign_prod
tar -xzf /backups/hospivexa_docs_YYYY-MM-DD.tar.gz -C /var/lib/hospivexa
cd /opt/hospivexa/backend
ENV_FILE=/etc/hospivexa/.env.production ./venv/bin/python -m database.migrate
```

Verify with `GET /health`, test logins for Platform Admin + one Hospital Admin, and confirm `worker.py` resumes pending jobs safely.

---

## 14. Troubleshooting Guide

| Issue | Likely Cause | Fix |
| --- | --- | --- |
| `DEMO safety guard blocked startup` | `APP_ENV=demo` with non-`_demo` `DB_NAME` | Set `DB_NAME=hospital_campaign_demo` in `.env.demo` |
| `Insecure production configuration detected` | Missing/short secrets, `FLASK_DEBUG=true`, `_demo` DB, or `SIMULATED_WHATSAPP_DISPATCH=true` | Fix every bullet listed in the startup error in `.env.production` |
| Forgot Password returns HTTP `503` | `SMTP_HOST` / `SMTP_FROM_EMAIL` not configured | Configure SMTP credentials or use admin-assisted reset |
| Webhook returns HTTP `403` | Missing/invalid `X-Hub-Signature-256` or missing `app_secret` | Verify hospital App Secret in **WhatsApp Setup** and keep `ALLOW_UNSIGNED_WEBHOOKS=false` |
| Campaigns stay `queued` in production | `ENABLE_EMBEDDED_SCHEDULER=false` and `worker.py` not running | Start and supervise `hospivexa-worker.service` (`backend/worker.py`) |
| `Could not decrypt credential` | `CREDENTIALS_ENCRYPTION_KEY` rotated or lost | Restore original Fernet key from secrets manager, or re-enter WhatsApp tokens in UI |
| CORS blocked in browser | `CORS_ORIGINS` mismatch | Set exact HTTPS origin (`https://app.your-domain.com`, no trailing slash) |

---

## Automated Tests

Tests run strictly against the isolated `hospital_campaign_test` database with mocked Meta API responses (never sends real WhatsApp messages or emails):

```powershell
cd D:\Hospital-WhatsApp-Campaign
.\backend\venv\Scripts\python.exe -m database.setup_test_db
.\backend\venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -v
npm --prefix frontend run build
```
