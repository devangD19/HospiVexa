 <p align="center">   <img src="frontend/public/assets/hospivexa-mark.png" alt="HospiVexa Logo" width="130" /> </p>

<h1 align="center">HospiVexa</h1>

<p align="center">   <strong>Multi-Hospital WhatsApp Communication Platform</strong> </p>

<p align="center">   <em>Connecting Hospitals, Caring for Patients.</em> </p>
# HospiVexa — Multi-Hospital WhatsApp Communication Platform

**Motto:** *Connecting Hospitals, Caring for Patients.*

**HospiVexa** is a self-service, multi-hospital SaaS platform for hospital administrators, campaign managers, and staff to manage patient communication contacts, WhatsApp subscription preferences (`subscribed` / `unsubscribed`), reusable message templates, a central Platform Template Library, reliable MySQL-backed WhatsApp campaigns, interactive analytics, and a RAG-based operational assistant (**HospiBot**) powered by the **official Meta WhatsApp Business Cloud API**.

> **Scope & Compliance Notice:** HospiVexa is a hospital communication and campaign engagement platform — **not** an ERP, EHR, or medical diagnosis system. All `1.0-draft` legal documents (Terms of Service, Privacy Policy, and Hospital Responsibility Policy) **must be reviewed by a qualified Indian legal professional before real-world production use**. Passing automated tests does not constitute guaranteed legal compliance or live Meta verification.

---

## 1. Key Capabilities (Phases 1–10)

| Phase | Module | Summary |
| --- | --- | --- |
| **1** | **Auth & OTP Recovery** | Separate Login, Hospital Registration, Email Verification, and 3-step Forgot Password (Email → 6-digit hashed OTP → New Password). Uses Werkzeug `scrypt`, JWT with `jti` revocation + `token_version`, rate limiting, audit logging, SMTP support, and dev/demo-only Local Email Preview / Demo OTP (strictly disabled in production). |
| **2** | **Self-Service Onboarding** | Registration → Email Verification → Hospital Profile & Representative → Private Document Uploads (or *Documents Not Applicable*) → **Automatic Workspace Activation** (no mandatory Platform Admin approval gate). |
| **3** | **Multi-Tenant RBAC & Staff** | Four backend-enforced roles (`super_admin`, `admin`, `campaign_manager`, `staff`), staff management, horizontal/vertical privilege protection, and strict server-side `hospital_id` resolution. |
| **4** | **Patient Contacts & Subscription** | Full patient CRUD, CSV import (column mapping) & formula-safe CSV export, tags, reusable segments, and simplified 2-state WhatsApp preference (`subscribed` / `unsubscribed` with default `unsubscribed`, automatic case-insensitive `STOP`/`UNSUBSCRIBE` opt-out and `START`/`SUBSCRIBE` re-opt-in via webhook). |
| **5** | **Templates & Platform Library** | Private hospital templates (CRUD, categories, variables, buttons, duplicate, archive/restore, interactive preview), central Platform Template Library (publish/unpublish/copy independent hospital drafts), and honest Meta status separation (`DRAFT` vs `SUBMITTED` vs `APPROVED`). |
| **6** | **WhatsApp Cloud API Config** | Per-hospital Fernet-encrypted credentials (`WABA ID`, `Phone Number ID`, `Access Token`, `App Secret`, `Webhook Verify Token`), explicit connection states (`not_configured`, `verification_required`, `connected`, `connection_failed`, `token_invalid`), read-only phone + WABA verification, disconnect, controlled test message, fail-closed HMAC-SHA256 webhooks, idempotent `webhook_events` deduplication, and metadata-only Platform Admin integration health. |
| **7** | **Campaign Engine & Queue** | 6-step campaign workflow, pre-launch eligibility summary, future-date & duplicate-schedule validation, durable MySQL queue (`FOR UPDATE SKIP LOCKED` with zero Redis/Celery), stale-lock recovery, pre-send status/subscription/archive/phone/template rechecks, exponential backoff, explicit `uncertain` handling for ambiguous `ReadTimeout`, pause/resume/cancel/retry-failed, archive/restore, and `campaign_events` activity timeline. |
| **8** | **Dashboards & Analytics** | Recharts-powered Hospital Dashboard & Analytics (`7d`/`30d`/`90d`/Custom range, delivery trends, campaign comparisons, subscription pie, status distribution, honest `—` for zero denominators, CSV export), Platform Admin Dashboard (hospital-wise aggregated usage with zero PII), and paginated/sanitized Platform Audit Logs. |
| **9** | **HospiBot (RAG Assistant)** | Read-only, MySQL-backed RAG assistant with provider-independent abstraction (`local_rag` default with zero paid API required, optional `openai_compatible`, or `disabled`), 8 seeded platform docs, private hospital SOP ingestion, hybrid cosine + keyword retrieval, allowlisted RBAC live analytics tools (zero arbitrary SQL), guardrails (prompt injection, medical advice, autonomous actions), PII/secret redaction, rate limiting, user-scoped conversation history, and floating chat widget. |
| **10** | **Rebranding & UI Polish** | Official **HospiVexa** standalone arch crest mark (`BrandMark`), HTML product name (`BrandName`), and `BrandIdentity` components; favicon; branded HTML email template; `#F7F6F2` / `#F0EEE8` / `#3F6A58` / `#292D2A` design system; `:focus-visible` accessibility; responsive mobile polish; and `React.lazy()` + Rollup code-splitting (**−70.7%** initial JS payload). |

---

## 2. System Architecture

```text
React 19 + Vite SPA (Code-Split + Recharts)
        │  /api, /health (Vite proxy in dev / Nginx in prod)
        ▼
Python 3.12 + Flask REST API (14 Blueprints, JWT + RBAC + Rate Limiter)
        │
        ├── MySQL 8.0+ (30 tables, migrations 001–013, mysql-connector-python)
        ├── Private Storage (hospital_documents + dev/demo local_mailbox outside web root)
        ├── Meta WhatsApp Business Cloud API (real in PROD / simulated in DEMO)
        ├── SMTP Email Service (real when configured / local preview in dev & demo)
        ├── HospiBot RAG Engine (local_rag default / optional openai_compatible LLM)
        └── backend/worker.py (durable MySQL dispatch worker — FOR UPDATE SKIP LOCKED)
```

**Strict Tech Stack:**
- **Frontend:** React 19, Vite 6, JavaScript, plain CSS, Recharts.
- **Backend:** Python 3.12, Flask, Flask Blueprints, service-layered architecture.
- **Database:** MySQL 8.0+ (`mysql-connector-python`) — required for `FOR UPDATE SKIP LOCKED`.
- **Integrations:** Official Meta WhatsApp Business Cloud API, stdlib SMTP, Fernet encryption at rest (`cryptography`), JWT + Werkzeug `scrypt`.
- **No unnecessary infrastructure:** No Redis, Celery, RabbitMQ, Kafka, MongoDB, Ollama, or external vector DB required.

### Environment Separation

| Environment | `APP_ENV` | Database | WhatsApp Dispatch | Local Email Preview / Demo OTP | Debug |
| --- | --- | --- | --- | --- | --- |
| Development | `development` | `hospital_campaign` | Real if configured (fail-closed) | Enabled when SMTP unset | Local only |
| College Demo | `demo` | `hospital_campaign_demo` | **Simulated only** (`simulated` status) | Enabled when SMTP unset | `false` |
| Production | `production` | Separate prod DB | Real per-hospital encrypted WABA | **Hard-disabled** | **Forced `false`** |

Use `ENV_FILE` to choose an environment file cleanly (e.g., `ENV_FILE=.env.demo` or `ENV_FILE=/etc/hospivexa/.env.production`).

---

## 3. Roles & Multi-Tenant Security

`hospital_id` is **always** resolved from the authenticated user's database record — never from frontend request bodies, query parameters, URL spoofing, webhook JSON bodies, or AI prompts.

| Role | Label | Key Permissions | Restrictions |
| --- | --- | --- | --- |
| `super_admin` (`hospital_id = NULL`) | **Platform Admin** | View registered hospitals & onboarding indicators, suspend/restore workspaces for safety, manage central Platform Template Library, view aggregate platform analytics, view WhatsApp integration health metadata, inspect sanitized audit logs, manage global HospiBot docs. | **Blocked (`403`)** from hospital patient records, message contents, private campaigns, private hospital SOPs, access tokens, and App Secrets. |
| `admin` | **Hospital Admin** | Full access within their own hospital: profile, documents, staff management, patients, segments, templates, WhatsApp setup & verification, campaign approval/launch/pause/resume/cancel/retry, analytics, logs, private HospiBot SOPs. | Cannot access other hospitals or assign `super_admin`. |
| `campaign_manager` | **Campaign Manager** | View patients/segments, manage templates, create/edit/duplicate/schedule/dispatch/pause/resume/cancel/retry campaigns, view campaign analytics & logs. | Cannot manage staff roles, approve campaigns (admin-only), delete records, opt-in patients, or configure WhatsApp credentials. |
| `staff` | **Hospital Staff** | View, add, and update permitted patient contacts and record WhatsApp subscription preferences; ask HospiBot contact-count and guide questions. | Cannot delete/restore patients, manage staff, edit templates, manage campaigns, configure WhatsApp, view campaign-level analytics/exports, or manage HospiBot docs. |

---

## 4. Database Schema (Migrations `001`–`013`, 30 Tables)

Migrations are versioned, additive, and idempotent (run via `python -m database.migrate`):

- **Core & Auth:** `schema_migrations`, `hospitals`, `admins`, `hospital_profiles`, `hospital_documents`, `hospital_verifications`, `legal_documents`, `legal_acceptances`, `email_verification_tokens`, `password_reset_tokens`, `password_reset_otps`, `revoked_tokens`, `admin_audit_logs`.
- **Patients & Preferences:** `patients`, `patient_tags`, `patient_segments`, `consent_audit_logs`.
- **Templates:** `whatsapp_templates`, `platform_template_library`.
- **WhatsApp & Webhooks:** `hospital_whatsapp_configs`, `webhook_events`, `message_logs`.
- **Campaign Engine & Queue:** `campaigns`, `campaign_recipients`, `dispatch_jobs`, `campaign_events`.
- **HospiBot RAG:** `hospibot_documents`, `hospibot_chunks`, `hospibot_conversations`, `hospibot_messages`.

| Migration | Purpose |
| --- | --- |
| `001_initial_schema.sql` | Initial patients, templates, campaigns, recipients, logs, consent audit tables. |
| `002_phase1_security_and_reliability.py` | Auth, audit logs, security/reliability columns. |
| `003_auth_roles_and_session_revocation.py` | RBAC roles, `token_version`, `revoked_tokens`. |
| `004_multi_hospital_onboarding.py` | Multi-hospital profiles, documents, legal acceptances, tokens. |
| `005_phase3_patients_segments_whatsapp_queue.py` | Extended patient fields, tags, segments, encrypted WA configs, `dispatch_jobs`. |
| `006_phase5_demo_simulation.py` | Explicit `simulated` status tracking and `is_simulated` flags. |
| `007_password_reset_otps.py` | Hashed 6-digit single-use OTP table for 3-step password recovery. |
| `008_self_service_activation.py` | Automatic workspace activation without manual approval gate. |
| `009_hospital_onboarding_polish.py` | `onboarding_completed_at`, `documents_not_applicable`, representative/PIN fields. |
| `010_template_library_and_categories.py` | `platform_template_library`, template categories, buttons, archive, source refs. |
| `011_whatsapp_connection_health.py` | `connection_status`, phone/WABA metadata, `last_success_at`, `last_webhook_at`, `webhook_events`. |
| `012_phase7_campaign_engine.py` | Campaign categories, timezone, lifecycle timestamps, `uncertain`/`cancelled`/`skipped_invalid` states, `campaign_events`. |
| `013_phase9_hospibot_rag.py` | `hospibot_documents`, `hospibot_chunks`, `hospibot_conversations`, `hospibot_messages` + 8 built-in docs. |

---

## 5. Windows Local Setup

### Prerequisites
- Python **3.12+**
- Node.js **20+** and npm
- MySQL **8.0+** (running locally on `127.0.0.1:3306`)

### Install Dependencies

```powershell
# Backend
cd D:\Hospital-WhatsApp-Campaign\backend
python -m venv venv
.\venv\Scripts\pip.exe install -r requirements.txt

# Frontend
cd D:\Hospital-WhatsApp-Campaign\frontend
npm install
```

### Standard Local Development (`backend/.env`)

```powershell
Copy-Item D:\Hospital-WhatsApp-Campaign\backend\.env.example D:\Hospital-WhatsApp-Campaign\backend\.env
# Edit backend/.env with your local MySQL credentials

cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe test_db.py
.\venv\Scripts\python.exe -m database.migrate
```

Start the servers:

```powershell
# Terminal 1 — Flask API (http://127.0.0.1:5000)
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe app.py

# Terminal 2 — React Vite Dev Server (http://localhost:5173)
cd D:\Hospital-WhatsApp-Campaign\frontend
npm run dev
```

---

## 6. Local Demo Mode (Safe Simulated Walkthrough)

The demo environment uses an isolated **`hospital_campaign_demo`** database and **`SIMULATED_WHATSAPP_DISPATCH=true`**. Real Meta API send endpoints are **never called**; simulated messages are strictly labeled `simulated` and excluded from real delivery metrics.

### Setup & Seed Demo DB

```powershell
Copy-Item D:\Hospital-WhatsApp-Campaign\.env.demo.example D:\Hospital-WhatsApp-Campaign\backend\.env.demo
# Fill in DB_USER, DB_PASSWORD, SECRET_KEY, JWT_SECRET_KEY, and CREDENTIALS_ENCRYPTION_KEY:
.\backend\venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
.\backend\venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

cd D:\Hospital-WhatsApp-Campaign\backend
$env:ENV_FILE=".env.demo"
.\venv\Scripts\python.exe -m database.migrate
.\venv\Scripts\python.exe -m database.seed_demo
```

### Run Demo Services

```powershell
# Terminal 1 — Demo Flask Backend (http://127.0.0.1:5000)
cd D:\Hospital-WhatsApp-Campaign\backend
$env:ENV_FILE=".env.demo"
$env:ENABLE_EMBEDDED_SCHEDULER="false"
.\venv\Scripts\python.exe app.py

# Terminal 2 — Optional Standalone Dispatch Worker
cd D:\Hospital-WhatsApp-Campaign\backend
$env:ENV_FILE=".env.demo"
.\venv\Scripts\python.exe worker.py

# Terminal 3 — Frontend UI (http://localhost:5173)
cd D:\Hospital-WhatsApp-Campaign\frontend
npm run dev
```

### Demo Accounts (Fictional Data Only)
Default password: **`DemoPass@2026!`** (override via `DEMO_SEED_PASSWORD` before seeding)

| Role | Hospital | Email |
| --- | --- | --- |
| Platform Admin (`super_admin`) | Platform-wide | `platform@hospivexa.demo` |
| Hospital Admin (`admin`) | Aarogya Care General Hospital | `admin@aarogyacare.demo` |
| Campaign Manager (`campaign_manager`) | Aarogya Care General Hospital | `campaigns@aarogyacare.demo` |
| Hospital Staff (`staff`) | Aarogya Care General Hospital | `staff@aarogyacare.demo` |
| Hospital Admin (`admin`) | Seva Multispeciality Hospital | `admin@sevahospital.demo` |

---

## 7. Environment Variables Reference

| Category | Variables | Notes |
| --- | --- | --- |
| **App & Env** | `APP_ENV`, `FLASK_ENV`, `FLASK_DEBUG`, `ENV_FILE`, `ENABLE_EMBEDDED_SCHEDULER`, `SIMULATED_WHATSAPP_DISPATCH` | `production` blocks `_demo`/`_test` DBs, debug mode, simulated dispatch, and unsigned webhooks. |
| **Database** | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_POOL_SIZE` | Use a least-privilege MySQL user in production. |
| **Security & Crypto** | `SECRET_KEY`, `JWT_SECRET_KEY`, `JWT_EXPIRATION_HOURS`, `JWT_REMEMBER_ME_HOURS`, `CREDENTIALS_ENCRYPTION_KEY`, `CORS_ORIGINS`, `PRIVATE_STORAGE_DIR` | Back up `CREDENTIALS_ENCRYPTION_KEY` separately — required to decrypt hospital WhatsApp tokens. |
| **SMTP & Local Preview** | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME` (alias `SMTP_USER`), `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS`, `LOCAL_EMAIL_PREVIEW`, `LOCAL_MAILBOX_DIR`, `APP_BASE_URL` | When SMTP is unset in dev/demo, emails & OTPs go to Local Email Preview. Production strictly returns `503`. |
| **WhatsApp & Queue** | `WHATSAPP_API_VERSION`, `WHATSAPP_API_TIMEOUT_SECONDS`, `ALLOW_UNSIGNED_WEBHOOKS`, `WEBHOOK_OPT_OUT_KEYWORDS`, `WEBHOOK_OPT_IN_KEYWORDS`, `CAMPAIGN_DISPATCH_MAX_RETRIES`, `DISPATCH_JOB_MAX_ATTEMPTS`, `DISPATCH_STALE_LOCK_SECONDS` | Per-hospital credentials are stored encrypted in `hospital_whatsapp_configs`. |
| **HospiBot AI / RAG** | `HOSPIBOT_LLM_PROVIDER` (`local_rag` / `openai_compatible` / `disabled`), `HOSPIBOT_API_KEY`, `HOSPIBOT_API_BASE_URL`, `HOSPIBOT_MODEL`, `HOSPIBOT_EMBEDDING_MODEL`, `HOSPIBOT_TIMEOUT_SECONDS`, `HOSPIBOT_RETENTION_DAYS`, `HOSPIBOT_RATE_LIMIT_MAX`, `HOSPIBOT_RATE_LIMIT_WINDOW_SECONDS` | Defaults to `local_rag` — no paid API or Ollama required. API keys are never exposed to the frontend. |

---

## 8. API Blueprints Overview

| Prefix | Blueprint | Purpose |
| --- | --- | --- |
| `/health`, `/api/info` | `system_bp` | Health check, runtime mode metadata (no secrets/exceptions leaked). |
| `/api/auth` | `auth_bp` | Login, logout, token revocation, email verify, 3-step OTP password recovery, staff CRUD, dev email previews. |
| `/api/hospitals` | `hospital_bp` | Public self-service hospital registration, profile editing, private document upload/replace/download. |
| `/api/legal` | `legal_bp` | Draft Terms, Privacy Policy, Hospital Responsibility Policy, and legal acceptances. |
| `/api/patients` | `patient_bp` | Patient CRUD, subscription status, CSV import/export, duplicate handling, tags. |
| `/api/segments` | `segment_bp` | Hospital-scoped reusable patient segments & previews. |
| `/api/templates` | `template_bp` | Private hospital template CRUD, categories, duplicate, archive/restore, preview, submit-to-Meta. |
| `/api/template-library`, `/api/platform/template-library` | `template_library_bp` | Central Platform Template Library CRUD/publish/archive & independent hospital copy. |
| `/api/whatsapp` | `whatsapp_bp` | Encrypted config GET/PUT/DELETE, read-only verify connection, test message, template sync, payload preview. |
| `/api/webhooks` | `webhook_bp` | Meta GET verify challenge, fail-closed HMAC POST webhook processing, idempotent dedup, `STOP`/`START` handling, hospital logs. |
| `/api/campaigns` | `campaign_bp` | Eligibility preview, CRUD, duplicate, approve, dispatch, pause/resume/cancel/retry-failed, archive/restore, run-scheduled. |
| `/api/analytics` | `analytics_bp` | Hospital KPIs, delivery trends, date filters (`7d`/`30d`/`90d`/custom), campaign breakdown, CSV export. |
| `/api/platform` | `platform_bp` | Hospital monitoring & safety suspensions, WhatsApp integration health metadata, aggregated platform analytics, paginated/sanitized audit logs. |
| `/api/hospibot` | `hospibot_bp` | Status, rate-limited chat, user-scoped conversation history/delete, tenant-isolated knowledge base CRUD, retention purge. |

---

## 9. Branding & Frontend Architecture

- **Brand components (`frontend/src/components/Icons.jsx`):**
  - `BrandMark` — renders **only** the standalone arch crest (`/assets/hospivexa-mark.png`).
  - `BrandName` — renders **only** `HospiVexa` as crisp HTML text.
  - `BrandIdentity` — combines `[BrandMark]` + `[BrandName]` with optional muted subtitle.
  - Responsive `.mobile-only-brand` prevents duplicate product branding side-by-side on desktop auth screens while preserving mobile clarity.
- **Official assets (`frontend/public/`):** `favicon.png`, `assets/hospivexa-mark.png`, `assets/hospivexa-logo-horizontal.png`, `assets/hospivexa-logo-light.png` (used in branded HTML email headers), `assets/hospivexa-logo-vertical.png`, `assets/hospivexa-logo-sheet.jpg`.
- **Palette:** Warm off-white `#F7F6F2`, stone `#F0EEE8`, muted sage `#3F6A58`, charcoal `#292D2A`.
- **Performance (Code-Splitting):** Route-level `React.lazy()` + `<Suspense>` and Rollup `manualChunks: { recharts: ['recharts'] }` reduced the initial entry bundle from **970.11 kB** (gzip `264.83 kB`) down to **284.79 kB** (gzip `83.77 kB`) — a **70.6% reduction** at startup.

---

## 10. Automated Testing & Build Verification

Tests run strictly against the isolated **`hospital_campaign_test`** database with mocked Meta HTTP and LLM calls (zero real emails or WhatsApp messages sent):

```powershell
cd D:\Hospital-WhatsApp-Campaign

# Prepare/migrate isolated test DB
Push-Location backend; .\venv\Scripts\python.exe -m database.setup_test_db; Pop-Location

# Run full backend regression suite (Phases 1–10: 60 tests)
.\backend\venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -v

# Build production frontend bundle
npm --prefix frontend run build
```

**Latest verified baseline:**
- Backend test suite: **60 / 60 passed (`OK`)**
- Frontend production build: **PASS** (zero warnings, `663` modules, `index-*.js` `284.79 kB` / gzip `83.77 kB`)
- Databases migrated to `013_phase9_hospibot_rag` (**30 tables**)

---

## 11. Known Limitations & Remaining Manual Checks

- **Live Meta Cloud API verification:** All Meta Graph API calls (connection verification, test message acceptance/rejection, template submission/sync, live webhooks) are verified via mocked HTTP responses until real hospital Meta credentials and a public HTTPS webhook URL are configured outside `DEMO` mode.
- **External LLM provider:** HospiBot defaults to zero-dependency `local_rag`; optional `openai_compatible` mode is tested with mocks and requires setting `HOSPIBOT_API_KEY` on the server if enabled.
- **Legal review:** Draft `1.0-draft` Terms of Service, Privacy Policy, and Hospital Responsibility Policy require review by qualified Indian legal counsel prior to any public deployment.
- **Local-first focus:** Designed and configured for local Windows development and demonstration; deployment examples exist in `deploy/` for reference if hosted later.

---

## 12. Troubleshooting

| Issue | Likely Cause | Fix |
| --- | --- | --- |
| `DEMO safety guard blocked startup` | `APP_ENV=demo` with a non-`_demo` `DB_NAME` | Set `DB_NAME=hospital_campaign_demo` in `backend/.env.demo`. |
| `Insecure production configuration detected` | Missing/short secrets, `FLASK_DEBUG=true`, `_demo`/`_test` DB, or simulated mode | Fix every item listed in the startup error. |
| Forgot Password returns HTTP `503` | SMTP unconfigured and `LOCAL_EMAIL_PREVIEW=false` | Configure SMTP env vars (or enable `LOCAL_EMAIL_PREVIEW=true` in dev/demo only). |
| Webhook returns HTTP `403` | Missing/invalid `X-Hub-Signature-256`, missing `app_secret`, or mismatched `phone_number_id` | Verify hospital App Secret in **WhatsApp Setup** and keep `ALLOW_UNSIGNED_WEBHOOKS=false`. |
| Live campaign send blocked (`400`) | Hospital WhatsApp config not verified or template not `APPROVED` | Run **Verify Connection** in **WhatsApp Setup** and select an active `APPROVED` template. |
| `Could not decrypt stored credential` | `CREDENTIALS_ENCRYPTION_KEY` changed or missing | Restore the original Fernet key or re-enter encrypted credentials in **WhatsApp Setup**. |
| Campaigns stay `queued` | `ENABLE_EMBEDDED_SCHEDULER=false` and `worker.py` not running | Start `backend/worker.py` (with matching `ENV_FILE`). |
| HospiBot returns `unavailable` | `HOSPIBOT_LLM_PROVIDER=disabled` or missing `HOSPIBOT_API_KEY` | Set `HOSPIBOT_LLM_PROVIDER=local_rag` or configure `HOSPIBOT_API_KEY`. |
