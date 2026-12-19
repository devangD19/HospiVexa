# Hospivexa — Multi-Hospital WhatsApp Communication Platform

A multi-hospital SaaS MVP for hospital administrators and staff to manage hospital onboarding, patient communication contacts, consent/opt-out preferences, reusable patient segments, WhatsApp templates, approval-gated campaigns, durable MySQL message dispatch, delivery tracking, and analytics through the **official Meta WhatsApp Business Cloud API**.

> **Scope & Compliance Note**: Hospivexa is a patient communication management platform, not a medical diagnosis or EHR system. All draft legal documents (`1.0-draft` Terms of Service, Privacy Policy, and Hospital Responsibility Policy) **must be reviewed by an Indian legal professional before any production launch**. Passing automated tests does not certify production readiness or legal compliance.

---

## Technology Stack

- **Frontend**: React.js (Vite), HTML5, CSS3, JavaScript (no extra router or UI framework)
- **Backend**: Python 3.12, Flask, REST APIs, PyJWT, Werkzeug Security, `cryptography` (Fernet)
- **Database**: MySQL 8.0 (`mysql-connector-python`, connection pooling, parameterized SQL queries, `FOR UPDATE SKIP LOCKED` dispatch queue)
- **Messaging Integration**: Official Meta WhatsApp Business Cloud API (`requests`, per-hospital encrypted credentials)

---

## Project Structure

```text
Hospital-WhatsApp-Campaign/
├── backend/
│   ├── config/settings.py               # Environment-driven configuration & production checks
│   ├── database/
│   │   ├── db.py                        # MySQL connection pool & context-managed cursor
│   │   ├── migrate.py                   # Authoritative idempotent migration runner (001–005)
│   │   ├── setup_test_db.py             # Isolated hospital_campaign_test database setup
│   │   ├── init_db.py                   # Legacy bootstrap wrapper
│   │   ├── schema.sql                   # Legacy Phase 1 baseline (use migrate.py instead)
│   │   └── migrations/
│   │       ├── 001_initial_schema.sql
│   │       ├── 002_phase1_security_and_reliability.py
│   │       ├── 003_auth_roles_and_session_revocation.py
│   │       ├── 004_multi_hospital_onboarding.py
│   │       └── 005_phase3_patients_segments_whatsapp_queue.py
│   ├── routes/                          # System, auth, hospital, platform, legal, patient,
│   │                                    # segment, template, whatsapp, campaign, webhook, analytics
│   ├── services/                        # Business logic, crypto, token, email, audit, rate limiter,
│   │                                    # dispatch queue, scheduler, webhook, validation
│   ├── tests/                           # Isolated test suite (mocked Meta API calls only)
│   ├── app.py                           # Flask application factory & dev server
│   ├── worker.py                        # Standalone durable MySQL dispatch worker
│   ├── test_db.py                       # Standalone MySQL connectivity check
│   ├── requirements.txt
│   └── .env.example
└── frontend/
    ├── src/
    │   ├── api/client.js                # REST API client
    │   ├── components/                  # Login, ForgotPassword, TokenAction, HospitalRegister,
    │   │                                # HospitalOnboarding, PlatformAdmin, LegalPage, Dashboard,
    │   │                                # Patients, Segments, Templates, Campaigns, WhatsappConfig,
    │   │                                # Analytics, Logs, Settings, HospiBotPlaceholder, Icons
    │   ├── styles/app.css               # Healthcare enterprise visual design system
    │   ├── App.jsx
    │   └── main.jsx
    ├── package.json
    ├── vite.config.js
    └── .env.example
```

---

## Roles & Tenant Isolation

- **Platform Admin (`super_admin`, `hospital_id = NULL`)**: Reviews hospital onboarding profiles and documents, approves/rejects/requests info/suspends hospitals. Intentionally blocked (`403`) from hospital patient, template, campaign, analytics, and message-log routes.
- **Hospital Admin (`admin`)**: Full workspace access inside their own verified hospital, including staff management, WhatsApp credentials, and campaign approval.
- **Campaign Manager (`campaign_manager`)**: Manages patients, tags, segments, templates, and draft campaigns inside their own hospital.
- **Staff / Viewer (`staff`)**: Read-only access inside their own hospital.

`hospital_id` is always resolved server-side from the authenticated user record — never from client-supplied request fields.

---

## Local Setup Instructions

### 1. Prerequisites
- Python 3.12+
- Node.js 20+ and npm
- MySQL 8.0+ (required for `FOR UPDATE SKIP LOCKED` dispatch queue locking)

### 2. Configure Environment Variables

Copy `backend/.env.example` to `backend/.env` and fill in your local values (never commit `.env`):

```powershell
Copy-Item backend\.env.example backend\.env
```

Generate strong secrets (keep them safe and do not lose `CREDENTIALS_ENCRYPTION_KEY`, or encrypted WhatsApp tokens will become unreadable):

```powershell
.\backend\venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
.\backend\venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 3. Install Dependencies

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
python -m venv venv
.\venv\Scripts\pip.exe install -r requirements.txt

cd D:\Hospital-WhatsApp-Campaign\frontend
npm install
```

### 4. Database Setup & Migrations

Ensure the `hospital_campaign` database exists in MySQL, then run the authoritative idempotent migrations (`001–005`):

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe test_db.py
.\venv\Scripts\python.exe -m database.migrate
```

For automated testing, create/update the isolated test database (tests refuse to run against the live database):

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe -m database.setup_test_db
```

### 5. Backend Startup (Development)

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe app.py
```

Runs on `http://127.0.0.1:5000`.

### 6. Dispatch Worker Startup

Run the durable MySQL dispatch worker in a separate terminal (safe to run alongside the Flask app; uses atomic `FOR UPDATE SKIP LOCKED` job claiming and stale-lock recovery):

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe worker.py
```

### 7. Frontend Startup (Development)

```powershell
cd D:\Hospital-WhatsApp-Campaign\frontend
npm run dev
```

Runs on `http://127.0.0.1:5173` (proxied to Flask `/api` and `/health`).

Direct links for email verification and password reset are supported on the frontend at:
- `/verify-email?token=<token>`
- `/reset-password?token=<token>`

---

## Environment Variables Reference

See `backend/.env.example` for the complete template (names only — never store real secrets in version control):

| Group | Variables | Notes |
| --- | --- | --- |
| Database | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_POOL_SIZE`, `DB_POOL_NAME` | MySQL 8.0 connection pool settings |
| Flask & Auth | `FLASK_ENV`, `FLASK_DEBUG`, `SECRET_KEY`, `JWT_SECRET_KEY`, `JWT_EXPIRATION_HOURS` | Production rejects missing/short secrets (< 32 chars) and `FLASK_DEBUG=true` |
| CORS & Rate Limits | `CORS_ORIGINS`, `LOGIN_RATE_LIMIT_*`, `REGISTER_RATE_LIMIT_*` | Never use `*` with credentials |
| Encryption | `CREDENTIALS_ENCRYPTION_KEY` | **Required in production** — Fernet key encrypting per-hospital WhatsApp tokens & secrets |
| Dispatch Queue | `DISPATCH_JOB_MAX_ATTEMPTS`, `DISPATCH_STALE_LOCK_SECONDS`, `CAMPAIGN_DISPATCH_*` | Bounded retries and stale-lock recovery |
| Webhooks | `ALLOW_UNSIGNED_WEBHOOKS`, `WEBHOOK_OPT_OUT_KEYWORDS`, `WEBHOOK_OPT_IN_KEYWORDS` | Keep `ALLOW_UNSIGNED_WEBHOOKS=false` in production; `cancel` is intentionally excluded |
| Global Meta Fallback | `WHATSAPP_API_VERSION`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_WEBHOOK_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_API_TIMEOUT_SECONDS` | Prefer configuring credentials per hospital via the **WhatsApp Setup** UI |
| Document Storage | `PRIVATE_STORAGE_DIR`, `MAX_DOCUMENT_BYTES` | Must stay outside publicly served frontend directories |
| Email (Optional) | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS`, `APP_BASE_URL` | Required for real email verification and password reset delivery |

---

## Meta WhatsApp Business Cloud API Setup (Per Hospital)

1. Create a Meta App in [Meta for Developers](https://developers.facebook.com/) and add the **WhatsApp** product.
2. Link the hospital's WhatsApp Business Account (WABA) and business phone number.
3. Generate a permanent **System User Access Token** with `whatsapp_business_messaging` and `whatsapp_business_management`.
4. As a verified Hospital Admin, open **WhatsApp Setup** in Hospivexa and enter the WABA ID, Phone Number ID, Access Token, App Secret, and Webhook Verify Token. Credentials are Fernet-encrypted at rest and never returned to the frontend.
5. Configure Meta's webhook callback URL over HTTPS to `https://<your-domain>/api/webhooks/whatsapp` and subscribe to `messages`. Incoming events are signature-verified (fail-closed) and routed to the matching hospital by `phone_number_id`.

---

## Automated Tests & Production Build

Backend test suite (runs strictly against `hospital_campaign_test` with mocked Meta API calls — never sends real WhatsApp messages):

```powershell
cd D:\Hospital-WhatsApp-Campaign
.\backend\venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -v
```

Frontend production build:

```powershell
cd D:\Hospital-WhatsApp-Campaign
npm --prefix frontend run build
```

---

## Production Deployment Checklist

- [ ] Complete **Indian legal counsel review** of all `1.0-draft` policies before onboarding real hospitals.
- [ ] Run Flask behind a production WSGI server (`gunicorn` on Linux or `waitress` on Windows) — never `app.py` dev server.
- [ ] Serve frontend build (`frontend/dist`) and proxy `/api` & `/health` behind HTTPS (TLS 1.2+) with Nginx/Caddy/load balancer.
- [ ] Set `FLASK_ENV=production`, `FLASK_DEBUG=false`, `ALLOW_UNSIGNED_WEBHOOKS=false`, and unique 32+ char `SECRET_KEY` and `JWT_SECRET_KEY`.
- [ ] Provision and securely back up a persistent `CREDENTIALS_ENCRYPTION_KEY` (key loss renders encrypted WhatsApp credentials unreadable).
- [ ] Configure real `SMTP_*` credentials and set `APP_BASE_URL` to the public HTTPS URL so email verification and password reset emails actually send.
- [ ] Run `backend/worker.py` as a supervised service (systemd / Windows Service / container) alongside the web app.
- [ ] Move or mount `PRIVATE_STORAGE_DIR` onto durable, private, non-public storage (or encrypted object storage) with strict OS permissions.
- [ ] Configure rate limiting at the reverse proxy or shared store if running multiple backend replicas (current limiter is in-process).
- [ ] Replace `backend/app.py` default SQL/API error logging with centralized log aggregation and uptime monitoring without logging tokens or PII.

## Backup & Recovery Recommendations

- **MySQL Database**: Schedule daily automated `mysqldump --single-transaction --routines --triggers` backups (encrypted at rest, stored off-host) plus point-in-time binary logs. Periodically test restoring into a staging database and re-running `python -m database.migrate` (idempotent).
- **Uploaded Hospital Documents (`PRIVATE_STORAGE_DIR`)**: Back up on the same schedule as MySQL using encrypted snapshots so `hospital_documents.storage_key` records stay consistent with stored files.
- **Encryption Key (`CREDENTIALS_ENCRYPTION_KEY`)**: Store in a dedicated secrets manager with versioned recovery access — never store only in the same server image as the database backup.
- **Queue Recovery**: After any backend or worker restart, `worker.py` automatically recovers stale `processing` jobs older than `DISPATCH_STALE_LOCK_SECONDS` and resumes pending jobs without duplicating already-sent messages.
