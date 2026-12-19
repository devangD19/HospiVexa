"""Idempotent College Demonstration database setup & seed script for Hospivexa.

SAFETY GUARD: Strictly refuses to run against any database not named
`hospital_campaign_demo` (or ending with `_demo`). Never touches live or
production databases.

Usage (from backend/):
    .\\venv\\Scripts\\python.exe -m database.seed_demo
"""

import json
import os
import sys
import uuid

from werkzeug.security import generate_password_hash

from config.settings import Config
from database.db import db_cursor, get_server_connection
from database.migrate import run_migrations

DEMO_DB_NAME = os.getenv("DEMO_DB_NAME", "hospital_campaign_demo").strip() or "hospital_campaign_demo"
DEMO_PASSWORD = os.getenv("DEMO_SEED_PASSWORD", "DemoPass@2026!")


def _assert_safe_demo_db(db_name):
    normalized = (db_name or "").strip().lower()
    if not (normalized == "hospital_campaign_demo" or normalized.endswith("_demo")):
        raise RuntimeError(
            f"REFUSING to seed non-demo database '{db_name}'. "
            "Set DEMO_DB_NAME to 'hospital_campaign_demo' or a name ending with '_demo'."
        )


def _ensure_demo_database(db_name):
    _assert_safe_demo_db(db_name)
    conn = get_server_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        conn.commit()
    finally:
        cur.close()
        if conn.is_connected():
            conn.close()
    return run_migrations(database=db_name)


def _upsert_hospital(cur, *, official_name, slug, email, phone, city, state, pin, reg_no, rep_name, rep_email, rep_phone):
    cur.execute("SELECT id FROM hospitals WHERE official_email = %s LIMIT 1", (email,))
    row = cur.fetchone()
    if row:
        return int(row["id"])

    cur.execute(
        """
        INSERT INTO hospitals (
            official_name, official_email, contact_number,
            verification_status, is_active, review_notes, reviewed_at
        ) VALUES (
            %s, %s, %s,
            'verified', TRUE, 'DEMO data only — not a real government verification.', UTC_TIMESTAMP()
        )
        """,
        (official_name, email, phone),
    )
    hid = int(cur.lastrowid)
    cur.execute(
        """
        INSERT INTO hospital_profiles (
            hospital_id, hospital_type, year_established, website,
            legal_entity_name, entity_type, registration_number,
            registration_authority, registration_state,
            registered_address, operating_address, city, state, pin_code, country,
            representative_name, representative_designation, representative_email,
            representative_phone, representative_authorized, submitted_at
        ) VALUES (
            %s, 'Multi-Speciality Hospital', 2012, NULL,
            %s, 'Trust', %s,
            'Maharashtra Medical Council (DEMO)', %s,
            %s, %s, %s, %s, %s, 'India',
            %s, 'Medical Superintendent', %s,
            %s, TRUE, UTC_TIMESTAMP()
        )
        """,
        (
            hid,
            f"{official_name} Healthcare Trust (DEMO)",
            reg_no,
            state,
            f"Plot 14, Civic Health Campus, {city} (Fictional Demo Address)",
            f"Plot 14, Civic Health Campus, {city} (Fictional Demo Address)",
            city,
            state,
            pin,
            rep_name,
            rep_email,
            rep_phone,
        ),
    )
    cur.execute(
        """
        INSERT INTO hospital_verifications (hospital_id, previous_status, new_status, reason)
        VALUES (%s, 'pending', 'verified', 'Seeded fictional hospital for college demonstration (DEMO only).')
        """,
        (hid,),
    )
    return hid


def _upsert_admin(cur, *, hospital_id, full_name, email, role, password_hash):
    cur.execute("SELECT id FROM admins WHERE email = %s LIMIT 1", (email,))
    row = cur.fetchone()
    if row:
        return int(row["id"])
    cur.execute(
        """
        INSERT INTO admins (hospital_id, full_name, email, password_hash, role, is_active, email_verified)
        VALUES (%s, %s, %s, %s, %s, TRUE, TRUE)
        """,
        (hospital_id, full_name, email, password_hash, role),
    )
    return int(cur.lastrowid)


def _record_legal_acceptances(cur, user_id, hospital_id):
    cur.execute("SELECT document_type, version FROM legal_documents WHERE is_active = TRUE")
    for doc in cur.fetchall():
        cur.execute(
            """
            SELECT id FROM legal_acceptances
            WHERE user_id = %s AND document_type = %s AND document_version = %s
            LIMIT 1
            """,
            (user_id, doc["document_type"], doc["version"]),
        )
        if not cur.fetchone():
            cur.execute(
                """
                INSERT INTO legal_acceptances (user_id, hospital_id, document_type, document_version, ip_address)
                VALUES (%s, %s, %s, %s, '127.0.0.1')
                """,
                (user_id, hospital_id, doc["document_type"], doc["version"]),
            )


def _upsert_patient(cur, hospital_id, created_by, p):
    cur.execute(
        "SELECT id FROM patients WHERE hospital_id = %s AND phone_number = %s LIMIT 1",
        (hospital_id, p["phone"]),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])

    cur.execute(
        """
        INSERT INTO patients (
            hospital_id, patient_code, full_name, phone_number, email,
            age, gender, preferred_language, department, category,
            tags, consent_status, opt_out_reason, notes, created_by
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'en', %s, %s, %s, %s, %s, 'Fictional DEMO record', %s)
        """,
        (
            hospital_id,
            p["code"],
            p["name"],
            p["phone"],
            p.get("email"),
            p["age"],
            p["gender"],
            p["dept"],
            p.get("category", "Outpatient"),
            ", ".join(p["tags"]),
            p["consent"],
            p.get("opt_out_reason"),
            created_by,
        ),
    )
    pid = int(cur.lastrowid)
    for tag in p["tags"]:
        cur.execute(
            """
            INSERT INTO patient_tags (hospital_id, patient_id, tag)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE id = id
            """,
            (hospital_id, pid, tag.strip().lower()),
        )
    cur.execute(
        """
        INSERT INTO consent_audit_logs (hospital_id, patient_id, previous_status, new_status, source, reason, changed_by)
        VALUES (%s, %s, NULL, %s, 'admin_ui', %s, %s)
        """,
        (
            hospital_id,
            pid,
            p["consent"],
            p.get("opt_out_reason") or "Fictional consent state seeded for college demo.",
            created_by,
        ),
    )
    return pid


def _upsert_segment(cur, hospital_id, created_by, name, description, filter_rules, cached_count):
    cur.execute(
        "SELECT id FROM patient_segments WHERE hospital_id = %s AND name = %s LIMIT 1",
        (hospital_id, name),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])
    cur.execute(
        """
        INSERT INTO patient_segments (hospital_id, name, description, filter_rules_json, cached_count, created_by)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (hospital_id, name, description, json.dumps(filter_rules), cached_count, created_by),
    )
    return int(cur.lastrowid)


def _upsert_template(cur, hospital_id, created_by, *, name, category, header, body, footer, status, h_vars=0, b_vars=0):
    cur.execute(
        "SELECT id FROM whatsapp_templates WHERE hospital_id = %s AND name = %s AND language_code = 'en' LIMIT 1",
        (hospital_id, name),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])
    cur.execute(
        """
        INSERT INTO whatsapp_templates (
            hospital_id, name, category, language_code,
            header_text, body_text, footer_text,
            variable_count, header_variable_count, body_variable_count,
            approval_status, created_by
        ) VALUES (%s, %s, %s, 'en', %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (hospital_id, name, category, header, body, footer, h_vars + b_vars, h_vars, b_vars, status, created_by),
    )
    return int(cur.lastrowid)


def _seed_demo_campaign(cur, *, hospital_id, admin_id, template_id, segment_id, name, description, status, recipients, vars_payload, simulate_results=False):
    cur.execute(
        "SELECT id FROM campaigns WHERE hospital_id = %s AND name = %s LIMIT 1",
        (hospital_id, name),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])

    eligible = [r for r in recipients if r["consent"] == "opted_in"]
    skipped = [r for r in recipients if r["consent"] != "opted_in"]
    sim_count = len(eligible) if simulate_results else 0
    approved_by = admin_id if status in {"approved", "scheduled", "completed"} else None

    cur.execute(
        """
        INSERT INTO campaigns (
            hospital_id, name, description, template_id, segment_id,
            template_variables_json, status,
            total_recipients, queued_count, sent_count, delivered_count,
            read_count, failed_count, skipped_count, simulated_count,
            created_by, approved_by, approved_at, started_at, completed_at
        ) VALUES (
            %s, %s, %s, %s, %s,
            %s, %s,
            %s, 0, 0, 0,
            0, 0, %s, %s,
            %s, %s, IF(%s IS NULL, NULL, UTC_TIMESTAMP()),
            IF(%s, NOW(), NULL), IF(%s, NOW(), NULL)
        )
        """,
        (
            hospital_id,
            name,
            description,
            template_id,
            segment_id,
            json.dumps(vars_payload),
            status,
            len(eligible),
            len(skipped),
            sim_count,
            admin_id,
            approved_by,
            approved_by,
            simulate_results,
            simulate_results,
        ),
    )
    cid = int(cur.lastrowid)

    for rec in eligible:
        del_status = "simulated" if simulate_results else "pending"
        sim_wamid = f"demo_sim_{uuid.uuid4().hex[:20]}" if simulate_results else None
        rendered = {"header": vars_payload.get("header", []), "body": [rec["name"], *vars_payload.get("body", [])[1:]]} if vars_payload.get("body") else {"header": [], "body": []}
        cur.execute(
            """
            INSERT INTO campaign_recipients (
                campaign_id, patient_id, phone_number, rendered_variables_json,
                whatsapp_message_id, delivery_status, sent_at
            ) VALUES (%s, %s, %s, %s, %s, %s, NULL)
            """,
            (cid, rec["id"], rec["phone"], json.dumps(rendered), sim_wamid, del_status),
        )
        rid = int(cur.lastrowid)
        if simulate_results:
            cur.execute(
                """
                INSERT INTO dispatch_jobs (
                    hospital_id, campaign_id, recipient_id, patient_id,
                    status, attempts, max_attempts, whatsapp_message_id
                ) VALUES (%s, %s, %s, %s, 'simulated', 1, 3, %s)
                """,
                (hospital_id, cid, rid, rec["id"], sim_wamid),
            )
            cur.execute(
                """
                INSERT INTO message_logs (
                    hospital_id, campaign_id, recipient_id, patient_id,
                    whatsapp_message_id, direction, event_type, status, is_simulated, payload_json
                ) VALUES (%s, %s, %s, %s, %s, 'outbound', 'simulated_send', 'simulated', TRUE, %s)
                """,
                (
                    hospital_id,
                    cid,
                    rid,
                    rec["id"],
                    sim_wamid,
                    json.dumps({"simulated": True, "mode": "demo", "note": "Fictional demo log — Meta API was NOT called."}),
                ),
            )

    for rec in skipped:
        reason = f"Excluded at campaign build: consent status is '{rec['consent']}'."
        cur.execute(
            """
            INSERT INTO campaign_recipients (
                campaign_id, patient_id, phone_number, rendered_variables_json,
                delivery_status, error_message
            ) VALUES (%s, %s, %s, %s, 'skipped_opt_out', %s)
            """,
            (cid, rec["id"], rec["phone"], json.dumps({"header": [], "body": []}), reason),
        )

    return cid


def seed_demo_database(db_name=None):
    target_db = (db_name or DEMO_DB_NAME).strip()
    _assert_safe_demo_db(target_db)
    mig = _ensure_demo_database(target_db)

    pw_hash = generate_password_hash(DEMO_PASSWORD)
    with db_cursor(commit=True, database=target_db) as cur:
        # 1. Platform Admin (hospital_id = NULL)
        _upsert_admin(
            cur,
            hospital_id=None,
            full_name="Hospivexa Demo Platform Admin",
            email="platform@hospivexa.demo",
            role="super_admin",
            password_hash=pw_hash,
        )

        # 2. Fictional Hospital A — Aarogya Care General Hospital (DEMO)
        hosp_a = _upsert_hospital(
            cur,
            official_name="Aarogya Care General Hospital (DEMO)",
            slug="aarogya-care-demo",
            email="contact@aarogyacare.demo",
            phone="+912025550101",
            city="Pune",
            state="Maharashtra",
            pin="411001",
            reg_no="MH-DEMO-PUNE-2026-001",
            rep_name="Dr. Meera Kulkarni",
            rep_email="admin@aarogyacare.demo",
            rep_phone="+919800000101",
        )
        admin_a = _upsert_admin(cur, hospital_id=hosp_a, full_name="Dr. Meera Kulkarni", email="admin@aarogyacare.demo", role="admin", password_hash=pw_hash)
        mgr_a = _upsert_admin(cur, hospital_id=hosp_a, full_name="Rohan Deshmukh", email="campaigns@aarogyacare.demo", role="campaign_manager", password_hash=pw_hash)
        _upsert_admin(cur, hospital_id=hosp_a, full_name="Priya Nair", email="staff@aarogyacare.demo", role="staff", password_hash=pw_hash)
        _record_legal_acceptances(cur, admin_a, hosp_a)

        # 3. Fictional Hospital B — Seva Multispeciality Hospital (DEMO)
        hosp_b = _upsert_hospital(
            cur,
            official_name="Seva Multispeciality Hospital (DEMO)",
            slug="seva-hospital-demo",
            email="contact@sevahospital.demo",
            phone="+917125550202",
            city="Nagpur",
            state="Maharashtra",
            pin="440001",
            reg_no="MH-DEMO-NGP-2026-002",
            rep_name="Dr. Vikram Joshi",
            rep_email="admin@sevahospital.demo",
            rep_phone="+919800000202",
        )
        admin_b = _upsert_admin(cur, hospital_id=hosp_b, full_name="Dr. Vikram Joshi", email="admin@sevahospital.demo", role="admin", password_hash=pw_hash)
        _upsert_admin(cur, hospital_id=hosp_b, full_name="Kavita Patil", email="staff@sevahospital.demo", role="staff", password_hash=pw_hash)
        _record_legal_acceptances(cur, admin_b, hosp_b)

        # 4. Fictional Patients (strictly administrative, non-medical)
        patients_a_data = [
            {"code": "AC-D-001", "name": "Aarav Sharma", "phone": "+919000001001", "email": "aarav.demo@example.invalid", "age": 34, "gender": "male", "dept": "General OPD", "tags": ["checkup", "opd"], "consent": "opted_in"},
            {"code": "AC-D-002", "name": "Sneha Iyer", "phone": "+919000001002", "email": "sneha.demo@example.invalid", "age": 29, "gender": "female", "dept": "Cardiology", "tags": ["followup", "cardiology"], "consent": "opted_in"},
            {"code": "AC-D-003", "name": "Rajesh Verma", "phone": "+919000001003", "email": "rajesh.demo@example.invalid", "age": 62, "gender": "male", "dept": "Cardiology", "tags": ["senior", "checkup"], "consent": "opted_in"},
            {"code": "AC-D-004", "name": "Ananya Menon", "phone": "+919000001004", "email": "ananya.demo@example.invalid", "age": 41, "gender": "female", "dept": "General OPD", "tags": ["health_camp", "opd"], "consent": "opted_in"},
            {"code": "AC-D-005", "name": "Kabir Patel", "phone": "+919000001005", "email": "kabir.demo@example.invalid", "age": 55, "gender": "male", "dept": "Orthopaedics", "tags": ["followup", "senior"], "consent": "opted_in"},
            {"code": "AC-D-006", "name": "Neha Gupta", "phone": "+919000001006", "email": "neha.demo@example.invalid", "age": 27, "gender": "female", "dept": "Paediatrics", "tags": ["vaccination", "opd"], "consent": "opted_in"},
            {"code": "AC-D-007", "name": "Suresh Rao", "phone": "+919000001007", "email": "suresh.demo@example.invalid", "age": 48, "gender": "male", "dept": "General OPD", "tags": ["health_camp"], "consent": "pending"},
            {"code": "AC-D-008", "name": "Pooja Kulkarni", "phone": "+919000001008", "email": "pooja.demo@example.invalid", "age": 36, "gender": "female", "dept": "Cardiology", "tags": ["followup"], "consent": "opted_out", "opt_out_reason": "Patient requested STOP (demo record)."},
            {"code": "AC-D-009", "name": "Vikramaditya Sen", "phone": "+919000001009", "email": "vikram.demo@example.invalid", "age": 67, "gender": "male", "dept": "General OPD", "tags": ["senior", "health_camp"], "consent": "opted_in"},
            {"code": "AC-D-010", "name": "Divya Kapoor", "phone": "+919000001010", "email": "divya.demo@example.invalid", "age": 32, "gender": "female", "dept": "Dental", "tags": ["checkup"], "consent": "pending"},
        ]
        patients_a = []
        for p in patients_a_data:
            pid = _upsert_patient(cur, hosp_a, mgr_a, p)
            patients_a.append({**p, "id": pid})

        patients_b_data = [
            {"code": "SM-D-001", "name": "Manish Tiwari", "phone": "+919000002001", "email": "manish.demo@example.invalid", "age": 45, "gender": "male", "dept": "General OPD", "tags": ["checkup", "opd"], "consent": "opted_in"},
            {"code": "SM-D-002", "name": "Ritu Chawla", "phone": "+919000002002", "email": "ritu.demo@example.invalid", "age": 38, "gender": "female", "dept": "ENT", "tags": ["followup"], "consent": "opted_in"},
            {"code": "SM-D-003", "name": "Arjun Malhotra", "phone": "+919000002003", "email": "arjun.demo@example.invalid", "age": 60, "gender": "male", "dept": "General OPD", "tags": ["senior"], "consent": "opted_in"},
            {"code": "SM-D-004", "name": "Sonal Jain", "phone": "+919000002004", "email": "sonal.demo@example.invalid", "age": 26, "gender": "female", "dept": "Dental", "tags": ["checkup"], "consent": "pending"},
            {"code": "SM-D-005", "name": "Deepak Mishra", "phone": "+919000002005", "email": "deepak.demo@example.invalid", "age": 52, "gender": "male", "dept": "Cardiology", "tags": ["followup"], "consent": "opted_out", "opt_out_reason": "Opted out via demo preference update."},
        ]
        patients_b = []
        for p in patients_b_data:
            pid = _upsert_patient(cur, hosp_b, admin_b, p)
            patients_b.append({**p, "id": pid})

        # 5. Reusable Patient Segments
        seg_a_camp = _upsert_segment(
            cur, hosp_a, mgr_a,
            "Opted-In OPD & Checkup Cohort",
            "Patients who opted in for general hospital updates and checkup notices.",
            {"consent_status": "opted_in", "tags": ["checkup", "opd"]},
            4,
        )
        seg_a_senior = _upsert_segment(
            cur, hosp_a, mgr_a,
            "Senior Citizens Outreach (55+)",
            "Opted-in patients aged 55 and above for preventive camp reminders.",
            {"consent_status": "opted_in", "min_age": 55},
            3,
        )
        seg_b_all = _upsert_segment(
            cur, hosp_b, admin_b,
            "Seva Opted-In Contacts",
            "All opted-in contacts strictly within Seva Multispeciality Hospital.",
            {"consent_status": "opted_in"},
            3,
        )

        # 6. WhatsApp Templates
        tpl_a_appt = _upsert_template(
            cur, hosp_a, mgr_a,
            name="opd_appointment_reminder",
            category="UTILITY",
            header="Aarogya Care Reminder",
            body="Hello {{1}}, this is a reminder for your scheduled visit at Aarogya Care on {{2}}. Reply STOP to opt out.",
            footer="Hospivexa DEMO Template",
            status="APPROVED",
            b_vars=2,
        )
        tpl_a_camp = _upsert_template(
            cur, hosp_a, mgr_a,
            name="preventive_health_camp_notice",
            category="UTILITY",
            header="Free Health Checkup Camp",
            body="Dear {{1}}, our community health checkup camp is open on {{2}} from 9 AM to 2 PM at the Main Campus. Reply STOP to unsubscribe.",
            footer="Hospivexa DEMO Template",
            status="APPROVED",
            b_vars=2,
        )
        _upsert_template(
            cur, hosp_a, mgr_a,
            name="holiday_hours_update",
            category="UTILITY",
            header=None,
            body="Hello {{1}}, please note our OPD hours for the upcoming holiday schedule.",
            footer="Pending Meta Review",
            status="PENDING",
            b_vars=1,
        )

        tpl_b_visit = _upsert_template(
            cur, hosp_b, admin_b,
            name="seva_visit_confirmation",
            category="UTILITY",
            header="Seva Hospital Desk",
            body="Hello {{1}}, thank you for registering with Seva Hospital. Our helpdesk will assist you on {{2}}.",
            footer="Hospivexa DEMO Template",
            status="APPROVED",
            b_vars=2,
        )

        # 7. Sample Campaigns (simulated completed + draft ready for live demo)
        _seed_demo_campaign(
            cur,
            hospital_id=hosp_a,
            admin_id=admin_a,
            template_id=tpl_a_appt,
            segment_id=seg_a_camp,
            name="OPD Reminder Batch (DEMO Simulated)",
            description="Completed simulated campaign illustrating consent filtering and demo-only logs.",
            status="completed",
            recipients=patients_a[:8],
            vars_payload={"header": [], "body": ["Patient", "24 Dec 2026"]},
            simulate_results=True,
        )
        _seed_demo_campaign(
            cur,
            hospital_id=hosp_a,
            admin_id=mgr_a,
            template_id=tpl_a_camp,
            segment_id=seg_a_senior,
            name="Winter Senior Health Camp (Ready to Approve)",
            description="Draft campaign ready for live college demo: preview -> approve -> simulated dispatch.",
            status="draft",
            recipients=[p for p in patients_a if p["age"] >= 55 or p["consent"] == "opted_out"],
            vars_payload={"header": [], "body": ["Patient", "28 Dec 2026"]},
            simulate_results=False,
        )
        _seed_demo_campaign(
            cur,
            hospital_id=hosp_b,
            admin_id=admin_b,
            template_id=tpl_b_visit,
            segment_id=seg_b_all,
            name="Seva Registration Welcome (DEMO Simulated)",
            description="Hospital B campaign used to verify strict tenant isolation from Hospital A.",
            status="completed",
            recipients=patients_b,
            vars_payload={"header": [], "body": ["Patient", "23 Dec 2026"]},
            simulate_results=True,
        )

    return {
        "database": target_db,
        "migrations_applied": mig["applied"],
        "tables_count": len(mig["tables"]),
        "demo_password_note": "Set via DEMO_SEED_PASSWORD or documented default for local college demo only.",
    }


if __name__ == "__main__":
    try:
        summary = seed_demo_database()
        print(f"DEMO database '{summary['database']}' seeded successfully.")
        print(f"Migrations applied: {summary['migrations_applied']}")
        print(f"Total tables: {summary['tables_count']}")
        print("Demo accounts created (fictional):")
        print("  Platform Admin:     platform@hospivexa.demo")
        print("  Hospital A Admin:   admin@aarogyacare.demo")
        print("  Hospital A Manager: campaigns@aarogyacare.demo")
        print("  Hospital A Staff:   staff@aarogyacare.demo")
        print("  Hospital B Admin:   admin@sevahospital.demo")
        print("  Hospital B Staff:   staff@sevahospital.demo")
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
