# Hospital WhatsApp Campaign Management System

A full-stack web application for hospital administrators to manage patient communication contacts, consent/opt-out preferences, WhatsApp message templates, scheduled campaigns, delivery tracking, and analytics through the **official Meta WhatsApp Business Cloud API**.

> **Scope Note**: This is a patient communication management platform, not a medical diagnosis or EHR system. Sensitive medical diagnoses are intentionally excluded.

---

## Technology Stack

- **Frontend**: React.js (Vite), HTML5, CSS3, JavaScript
- **Backend**: Python 3.12, Flask, REST APIs, PyJWT, Werkzeug Security
- **Database**: MySQL 8.0 (`mysql-connector-python`, parameterized SQL queries)
- **Messaging Integration**: Official Meta WhatsApp Business Cloud API (`requests`)

---

## Project Structure

```text
Hospital-WhatsApp-Campaign/
├── backend/
│   ├── config/
│   │   └── settings.py          # Environment-driven configuration
│   ├── database/
│   │   ├── db.py                # MySQL connection & context-managed cursor
│   │   ├── schema.sql           # MySQL DDL (7 normalized tables)
│   │   └── init_db.py           # Idempotent schema initialization script
│   ├── routes/
│   │   ├── system_routes.py     # /, /health, /api/info
│   │   ├── auth_routes.py       # /api/auth/*
│   │   ├── patient_routes.py    # /api/patients/* + CSV import/template
│   │   ├── template_routes.py   # /api/templates/*
│   │   ├── whatsapp_routes.py   # /api/whatsapp/*
│   │   ├── campaign_routes.py   # /api/campaigns/*
│   │   ├── webhook_routes.py    # /api/webhooks/whatsapp & /api/webhooks/logs
│   │   └── analytics_routes.py  # /api/analytics/* & CSV export
│   ├── services/
│   │   ├── auth_service.py      # Password hashing, JWT tokens, RBAC
│   │   ├── patient_service.py   # Contact CRUD, consent audit, CSV validation
│   │   ├── template_service.py  # Template validation & placeholder rendering
│   │   ├── whatsapp_service.py  # Meta Cloud API client & webhook signature check
│   │   ├── campaign_service.py  # Audience targeting, opt-out guard, dispatch
│   │   ├── scheduler_service.py # Due scheduled campaign processor
│   │   ├── webhook_service.py   # Delivery status & STOP/START opt-out handling
│   │   ├── analytics_service.py # KPI aggregations & campaign CSV report export
│   │   ├── validation.py        # Input validation & phone normalization
│   │   └── errors.py            # Structured APIError exception
│   ├── tests/
│   │   └── test_api.py          # Automated end-to-end backend test suite
│   ├── app.py                   # Flask application factory
│   ├── test_db.py               # Standalone MySQL connectivity test
│   ├── requirements.txt
│   └── .env.example
└── frontend/
    ├── src/
    │   ├── api/client.js        # REST API client
    │   ├── components/          # Login, Dashboard, Patients, Templates, Campaigns, Analytics, Logs, Settings
    │   ├── styles/app.css
    │   ├── App.jsx
    │   └── main.jsx
    ├── index.html
    ├── package.json
    ├── vite.config.js
    └── .env.example
```

---

## Local Setup & Running

### 1. Database Setup (MySQL)

1. Ensure MySQL Server is running and database `hospital_campaign` exists.
2. Copy `backend/.env.example` to `backend/.env` and fill in your credentials (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `SECRET_KEY`, `JWT_SECRET_KEY`).
3. Initialize tables:

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe -m database.init_db
```

### 2. Backend Server (Flask)

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe test_db.py
.\venv\Scripts\python.exe app.py
```

Backend runs on `http://127.0.0.1:5000`.

### 3. Frontend Server (React + Vite)

```powershell
cd D:\Hospital-WhatsApp-Campaign\frontend
npm install
npm run dev
```

Frontend runs on `http://localhost:5173` (proxied to Flask `/api` and `/health`).

### 4. First-Run Super Admin Setup

Open `http://localhost:5173` in your browser. When no admin exists in MySQL yet, the login screen automatically displays **Initial Super Admin Setup** to create your first account.

---

## Meta WhatsApp Business Cloud API Setup (External Requirements)

To send live WhatsApp messages and receive delivery/opt-out webhooks:

1. Create a Meta App in the [Meta for Developers](https://developers.facebook.com/) portal and add the **WhatsApp** product.
2. Link your WhatsApp Business Account (WABA) and business phone number.
3. Generate a permanent **System User Access Token** with `whatsapp_business_messaging` and `whatsapp_business_management` permissions.
4. Set these values in `backend/.env`:
   - `WHATSAPP_PHONE_NUMBER_ID`
   - `WHATSAPP_BUSINESS_ACCOUNT_ID`
   - `WHATSAPP_ACCESS_TOKEN`
   - `WHATSAPP_WEBHOOK_VERIFY_TOKEN`
   - `WHATSAPP_APP_SECRET`
5. Expose your backend over HTTPS (e.g., ngrok for local testing or your production domain) and configure the Meta Webhook URL to:
   - `https://<your-domain>/api/webhooks/whatsapp`
   - Subscribe to `messages`.

---

## Running Automated Tests

```powershell
cd D:\Hospital-WhatsApp-Campaign\backend
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

Frontend production build check:

```powershell
cd D:\Hospital-WhatsApp-Campaign\frontend
npm run build
```

---

## Security & Compliance Highlights

- Parameterized SQL queries (`%s`) across every database query to prevent SQL injection.
- Password hashing via `werkzeug.security.generate_password_hash` and stateless Bearer JWT authentication.
- Public self-registration locked after the first `super_admin` is created; subsequent admins require `super_admin` authorization.
- Strict patient consent enforcement: `opted_out` contacts are skipped automatically on audience selection and re-checked right before sending, with every change logged in `consent_audit_logs`.
- Automatic WhatsApp `STOP` / `UNSUBSCRIBE` / `START` reply handling via webhooks.
- All credentials kept in `.env` (excluded via `.gitignore`) and never exposed to the React frontend.
