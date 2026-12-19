"""Migration 004: Multi-hospital onboarding, verification, tenant isolation, legal docs, and tokens.

Strictly additive and non-destructive.
- Creates an initial verified hospital for any pre-existing hospital data.
- Keeps existing super_admin accounts as Platform Admins (hospital_id = NULL).
- Preserves all existing IDs, relationships, and records.
"""

LEGAL_SEED_DOCS = [
    (
        "terms_of_service",
        "1.0-draft",
        "Terms of Service",
        """DRAFT — FOR LEGAL REVIEW BY AN INDIAN LEGAL PROFESSIONAL BEFORE PRODUCTION LAUNCH.

1. Scope of Service
Hospivexa provides a software platform enabling verified hospitals and authorized staff to manage patient communication preferences, approved WhatsApp message templates, campaigns, and delivery reports.

2. Account Eligibility & Hospital Verification
Only duly authorized hospitals and healthcare establishments may register. Uploading a registration certificate or operating licence does not constitute automatic verification. Workspace activation requires deliberate review and approval by a Hospivexa Platform Administrator. Hospivexa does not claim government registry verification unless an official external registry check has been explicitly performed and recorded.

3. Hospital Responsibilities
- Submit genuine, accurate, and up-to-date registration details and supporting documents.
- Ensure every user account added under the hospital is properly authorized, supervised, and revoked when staff leave.
- Maintain lawful basis and valid patient consent before storing contact details or sending WhatsApp communications.
- Comply with all applicable Indian laws (including the Digital Personal Data Protection Act, 2023 as applicable) and Meta WhatsApp Business Platform policies.

4. Prohibited Activities
Fraudulent registration, impersonation, submission of forged certificates, unauthorized access to another hospital's records, spam, unsolicited bulk messaging, or unlawful patient communications are strictly prohibited.

5. Suspension, Termination & Reporting
Hospivexa may restrict, suspend, or terminate access to any account or hospital workspace where violations, security risks, or suspected fraud are identified, subject to applicable law. Where justified, Hospivexa may report unlawful activity to competent authorities or pursue appropriate legal remedies.

6. Platform Operations & Liability
Hospivexa maintains reasonable technical and organizational safeguards for platform availability and data isolation. Specific contractual liability limits and service levels must be finalized by qualified Indian legal counsel prior to commercial launch.

7. Updates to These Terms
When material updates are published, Hospivexa increments the document version and records renewed user acceptance before applying updated obligations.""",
    ),
    (
        "privacy_policy",
        "1.0-draft",
        "Privacy Policy",
        """DRAFT — FOR LEGAL REVIEW BY AN INDIAN LEGAL PROFESSIONAL BEFORE PRODUCTION LAUNCH.

1. Information We Collect
- Hospital onboarding details: official name, hospital type, legal entity details, registration/licence identifiers, address, representative contact information, and uploaded verification documents.
- User account data: name, work email, mobile number, role, hashed password, login audit records, and legal acceptance timestamps.
- Patient communication contacts: name, phone number, optional patient code, preferred language, department, tags, consent status, and delivery logs. Sensitive medical diagnoses are intentionally excluded.

2. Purpose of Processing
Information is processed solely to verify hospital accounts, enforce role-based and tenant-isolated access, manage patient opt-in/opt-out consent, dispatch approved WhatsApp communications, maintain security audit trails, and produce aggregate analytics.

3. Storage of Hospital Verification Documents
Uploaded verification certificates (PDF/JPG/PNG) are stored in private server storage outside publicly served frontend directories using generated non-guessable filenames. Files are served only through authenticated authorization checks to the owning hospital and authorized Platform Administrators.

4. Patient Data Access & Tenant Isolation
Patient contact records are strictly scoped by hospital identifier (hospital_id). One hospital cannot access or modify another hospital's data. Platform Administrators manage onboarding and verification and are not granted unrestricted access to hospital patient records.

5. Retention & Deletion
Consent audit logs and verification history are preserved for compliance traceability. Archived patient contacts are soft-deleted rather than erasing historical consent records. Final statutory retention periods must be confirmed with legal counsel.

6. Security Measures
Safeguards include password hashing, token revocation, role-based authorization, HMAC-verified webhooks, parameterized SQL queries, private file storage, rate limiting, and immutable audit logs.

7. Privacy Grievances & Contact
For privacy inquiries, correction requests, or grievance redressal under applicable Indian data protection law, contact your hospital's Data Protection Officer or Hospivexa Support (replace with designated Grievance Officer name, email, and address before production launch).""",
    ),
    (
        "hospital_responsibility_policy",
        "1.0-draft",
        "Hospital Responsibility Policy",
        """DRAFT — FOR LEGAL REVIEW BY AN INDIAN LEGAL PROFESSIONAL BEFORE PRODUCTION LAUNCH.

1. Primary Operational Accountability
Each registered hospital is responsible for the accuracy of its profile data, the authenticity of submitted licences and certificates, the conduct of its authorized users, and the lawfulness of all patient communications sent through its workspace.

2. Staff & Role Governance
Hospital Admins must assign least-privilege roles (Hospital Admin, Campaign Manager, Viewer / Staff), safeguard credentials, promptly deactivate departed staff, and review communication audit logs periodically.

3. Patient Consent & Communication Ethics
Hospitals must obtain and retain appropriate patient opt-in permissions before sending campaigns, honor STOP/opt-out replies promptly, avoid sharing sensitive clinical diagnoses over WhatsApp marketing/utility messages, and follow Meta WhatsApp Business policies.

4. Document Authenticity & Enforcement
Submitting altered, expired, or forged documents, or misrepresenting authorization to act on behalf of a hospital, violates platform terms and may result in immediate rejection, suspension, termination, and referral to competent authorities where justified under applicable law.

5. Shared Responsibility
Hospivexa remains responsible for operating reasonable platform security controls, tenant isolation mechanisms, and verification workflows as described in our Terms of Service and Privacy Policy. Nothing in this policy waives statutory obligations applicable to Hospivexa under Indian law.""",
    ),
]


def _table_exists(cur, table):
    cur.execute(
        "SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s LIMIT 1",
        (table,),
    )
    return cur.fetchone() is not None


def _column_exists(cur, table, column):
    cur.execute(
        """
        SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
        LIMIT 1
        """,
        (table, column),
    )
    return cur.fetchone() is not None


def _index_exists(cur, table, index_name):
    cur.execute(
        """
        SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND INDEX_NAME = %s
        LIMIT 1
        """,
        (table, index_name),
    )
    return cur.fetchone() is not None


def _fk_exists(cur, table, constraint_name):
    cur.execute(
        """
        SELECT 1 FROM INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = %s AND CONSTRAINT_NAME = %s
        LIMIT 1
        """,
        (table, constraint_name),
    )
    return cur.fetchone() is not None


def upgrade(cur):
    # 1. Core hospitals table
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospitals (
            id INT AUTO_INCREMENT PRIMARY KEY,
            official_name VARCHAR(200) NOT NULL,
            official_email VARCHAR(190) NOT NULL,
            contact_number VARCHAR(25) NULL,
            verification_status ENUM(
                'pending',
                'under_review',
                'additional_info_required',
                'verified',
                'rejected',
                'suspended'
            ) NOT NULL DEFAULT 'pending',
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            rejection_reason TEXT NULL,
            review_notes TEXT NULL,
            reviewed_by INT NULL,
            reviewed_at DATETIME NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_hospitals_email (official_email),
            INDEX idx_hospitals_status (verification_status),
            CONSTRAINT fk_hospitals_reviewed_by
                FOREIGN KEY (reviewed_by) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # 2. Hospital profile table (Sections A, B, C, D)
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospital_profiles (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NOT NULL,
            hospital_type VARCHAR(100) NULL,
            year_established SMALLINT NULL,
            website VARCHAR(255) NULL,
            legal_entity_name VARCHAR(200) NULL,
            entity_type VARCHAR(100) NULL,
            registration_number VARCHAR(120) NULL,
            registration_authority VARCHAR(160) NULL,
            registration_state VARCHAR(100) NULL,
            issue_date DATE NULL,
            expiry_date DATE NULL,
            gstin VARCHAR(20) NULL,
            registered_address VARCHAR(500) NULL,
            operating_address VARCHAR(500) NULL,
            city VARCHAR(100) NULL,
            state VARCHAR(100) NULL,
            pin_code VARCHAR(15) NULL,
            country VARCHAR(80) NOT NULL DEFAULT 'India',
            representative_name VARCHAR(120) NULL,
            representative_designation VARCHAR(100) NULL,
            representative_email VARCHAR(190) NULL,
            representative_phone VARCHAR(25) NULL,
            representative_authorized BOOLEAN NOT NULL DEFAULT FALSE,
            submitted_at DATETIME NULL,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_profile_hospital (hospital_id),
            CONSTRAINT fk_profile_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # 3. Hospital verification documents (private server-side files)
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospital_documents (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NOT NULL,
            document_type ENUM(
                'registration_certificate',
                'operating_licence',
                'legal_entity_certificate',
                'authorisation_letter',
                'supporting_document'
            ) NOT NULL,
            original_filename VARCHAR(255) NOT NULL,
            stored_filename VARCHAR(120) NOT NULL,
            storage_path VARCHAR(500) NOT NULL,
            mime_type VARCHAR(100) NOT NULL,
            file_size_bytes INT NOT NULL,
            sha256_checksum VARCHAR(64) NOT NULL,
            uploaded_by INT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_hdocs_hospital (hospital_id),
            CONSTRAINT fk_hdocs_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_hdocs_uploaded_by
                FOREIGN KEY (uploaded_by) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # 4. Hospital verification history (audit trail)
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospital_verifications (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NOT NULL,
            previous_status VARCHAR(40) NULL,
            new_status VARCHAR(40) NOT NULL,
            reason TEXT NULL,
            changed_by INT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_hver_hospital (hospital_id),
            CONSTRAINT fk_hver_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_hver_changed_by
                FOREIGN KEY (changed_by) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # 5. Legal documents & acceptances
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS legal_documents (
            id INT AUTO_INCREMENT PRIMARY KEY,
            document_type ENUM(
                'terms_of_service',
                'privacy_policy',
                'hospital_responsibility_policy'
            ) NOT NULL,
            version VARCHAR(40) NOT NULL,
            title VARCHAR(160) NOT NULL,
            content TEXT NOT NULL,
            is_draft BOOLEAN NOT NULL DEFAULT TRUE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_legal_type_version (document_type, version)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS legal_acceptances (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            hospital_id INT NULL,
            document_type ENUM(
                'terms_of_service',
                'privacy_policy',
                'hospital_responsibility_policy'
            ) NOT NULL,
            document_version VARCHAR(40) NOT NULL,
            accepted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            ip_address VARCHAR(64) NULL,
            INDEX idx_legal_acc_user (user_id),
            INDEX idx_legal_acc_hospital (hospital_id),
            CONSTRAINT fk_legal_acc_user
                FOREIGN KEY (user_id) REFERENCES admins(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_legal_acc_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    for doc_type, version, title, content in LEGAL_SEED_DOCS:
        cur.execute(
            """
            INSERT INTO legal_documents (document_type, version, title, content, is_draft, is_active)
            VALUES (%s, %s, %s, %s, TRUE, TRUE)
            ON DUPLICATE KEY UPDATE id = id
            """,
            (doc_type, version, title, content),
        )

    # 6. Email verification & password reset tokens (hashed single-use)
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS email_verification_tokens (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            token_hash VARCHAR(64) NOT NULL,
            expires_at DATETIME NOT NULL,
            used_at DATETIME NULL DEFAULT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_email_verify_hash (token_hash),
            INDEX idx_email_verify_user (user_id),
            CONSTRAINT fk_email_verify_user
                FOREIGN KEY (user_id) REFERENCES admins(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            token_hash VARCHAR(64) NOT NULL,
            expires_at DATETIME NOT NULL,
            used_at DATETIME NULL DEFAULT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_pw_reset_hash (token_hash),
            INDEX idx_pw_reset_user (user_id),
            CONSTRAINT fk_pw_reset_user
                FOREIGN KEY (user_id) REFERENCES admins(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # 7. Extend admins table (keep existing super_admin as Platform Admin with hospital_id = NULL)
    if not _column_exists(cur, "admins", "hospital_id"):
        cur.execute("ALTER TABLE admins ADD COLUMN hospital_id INT NULL DEFAULT NULL AFTER id")
    if not _column_exists(cur, "admins", "mobile_number"):
        cur.execute("ALTER TABLE admins ADD COLUMN mobile_number VARCHAR(25) NULL DEFAULT NULL AFTER email")
    if not _column_exists(cur, "admins", "email_verified"):
        cur.execute("ALTER TABLE admins ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT FALSE AFTER is_active")
        # Existing pre-migration accounts are preserved as already verified
        cur.execute("UPDATE admins SET email_verified = TRUE")
    if not _column_exists(cur, "admins", "email_verified_at"):
        cur.execute("ALTER TABLE admins ADD COLUMN email_verified_at DATETIME NULL DEFAULT NULL AFTER email_verified")
    if not _index_exists(cur, "admins", "idx_admins_hospital"):
        cur.execute("ALTER TABLE admins ADD INDEX idx_admins_hospital (hospital_id)")
    if not _fk_exists(cur, "admins", "fk_admins_hospital"):
        cur.execute(
            """
            ALTER TABLE admins
            ADD CONSTRAINT fk_admins_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE RESTRICT
            """
        )

    # 8. Create initial hospital for any pre-existing non-platform data
    cur.execute(
        """
        INSERT INTO hospitals (official_name, official_email, verification_status, is_active, review_notes)
        VALUES ('Initial Hospital Workspace', 'initial-hospital@hospivexa.local', 'verified', TRUE, 'Created automatically by migration 004 for legacy data continuity')
        ON DUPLICATE KEY UPDATE id = id
        """
    )
    cur.execute("SELECT id FROM hospitals WHERE official_email = 'initial-hospital@hospivexa.local' LIMIT 1")
    row = cur.fetchone()
    default_hospital_id = row["id"] if isinstance(row, dict) else row[0]

    # Attach existing non-super_admin users to the initial hospital
    cur.execute(
        "UPDATE admins SET hospital_id = %s WHERE hospital_id IS NULL AND role != 'super_admin'",
        (default_hospital_id,),
    )

    # 9. Add hospital_id to patients, whatsapp_templates, campaigns, message_logs, consent_audit_logs, admin_audit_logs
    # patients
    if not _column_exists(cur, "patients", "hospital_id"):
        cur.execute("ALTER TABLE patients ADD COLUMN hospital_id INT NULL DEFAULT NULL AFTER id")
        cur.execute("UPDATE patients SET hospital_id = %s WHERE hospital_id IS NULL", (default_hospital_id,))
        cur.execute("ALTER TABLE patients MODIFY COLUMN hospital_id INT NOT NULL")
    if _index_exists(cur, "patients", "uq_patients_phone"):
        cur.execute("ALTER TABLE patients DROP INDEX uq_patients_phone")
    if _index_exists(cur, "patients", "uq_patients_code"):
        cur.execute("ALTER TABLE patients DROP INDEX uq_patients_code")
    if not _index_exists(cur, "patients", "uq_patients_hospital_phone"):
        cur.execute("ALTER TABLE patients ADD UNIQUE KEY uq_patients_hospital_phone (hospital_id, phone_number)")
    if not _index_exists(cur, "patients", "uq_patients_hospital_code"):
        cur.execute("ALTER TABLE patients ADD UNIQUE KEY uq_patients_hospital_code (hospital_id, patient_code)")
    if not _fk_exists(cur, "patients", "fk_patients_hospital"):
        cur.execute(
            """
            ALTER TABLE patients
            ADD CONSTRAINT fk_patients_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE RESTRICT
            """
        )

    # whatsapp_templates
    if not _column_exists(cur, "whatsapp_templates", "hospital_id"):
        cur.execute("ALTER TABLE whatsapp_templates ADD COLUMN hospital_id INT NULL DEFAULT NULL AFTER id")
        cur.execute("UPDATE whatsapp_templates SET hospital_id = %s WHERE hospital_id IS NULL", (default_hospital_id,))
        cur.execute("ALTER TABLE whatsapp_templates MODIFY COLUMN hospital_id INT NOT NULL")
    if _index_exists(cur, "whatsapp_templates", "uq_template_name_lang"):
        cur.execute("ALTER TABLE whatsapp_templates DROP INDEX uq_template_name_lang")
    if not _index_exists(cur, "whatsapp_templates", "uq_template_hospital_name_lang"):
        cur.execute(
            "ALTER TABLE whatsapp_templates ADD UNIQUE KEY uq_template_hospital_name_lang (hospital_id, name, language_code)"
        )
    if not _fk_exists(cur, "whatsapp_templates", "fk_templates_hospital"):
        cur.execute(
            """
            ALTER TABLE whatsapp_templates
            ADD CONSTRAINT fk_templates_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE RESTRICT
            """
        )

    # campaigns
    if not _column_exists(cur, "campaigns", "hospital_id"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN hospital_id INT NULL DEFAULT NULL AFTER id")
        cur.execute("UPDATE campaigns SET hospital_id = %s WHERE hospital_id IS NULL", (default_hospital_id,))
        cur.execute("ALTER TABLE campaigns MODIFY COLUMN hospital_id INT NOT NULL")
    if not _index_exists(cur, "campaigns", "idx_campaigns_hospital_status"):
        cur.execute("ALTER TABLE campaigns ADD INDEX idx_campaigns_hospital_status (hospital_id, status)")
    if not _fk_exists(cur, "campaigns", "fk_campaigns_hospital"):
        cur.execute(
            """
            ALTER TABLE campaigns
            ADD CONSTRAINT fk_campaigns_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE RESTRICT
            """
        )

    # message_logs
    if not _column_exists(cur, "message_logs", "hospital_id"):
        cur.execute("ALTER TABLE message_logs ADD COLUMN hospital_id INT NULL DEFAULT NULL AFTER id")
        cur.execute(
            """
            UPDATE message_logs ml
            LEFT JOIN campaigns c ON ml.campaign_id = c.id
            LEFT JOIN patients p ON ml.patient_id = p.id
            SET ml.hospital_id = COALESCE(c.hospital_id, p.hospital_id, %s)
            WHERE ml.hospital_id IS NULL
            """,
            (default_hospital_id,),
        )
    if not _index_exists(cur, "message_logs", "idx_msg_logs_hospital_created"):
        cur.execute("ALTER TABLE message_logs ADD INDEX idx_msg_logs_hospital_created (hospital_id, created_at)")
    if not _fk_exists(cur, "message_logs", "fk_msg_logs_hospital"):
        cur.execute(
            """
            ALTER TABLE message_logs
            ADD CONSTRAINT fk_msg_logs_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE SET NULL
            """
        )

    # consent_audit_logs
    if not _column_exists(cur, "consent_audit_logs", "hospital_id"):
        cur.execute("ALTER TABLE consent_audit_logs ADD COLUMN hospital_id INT NULL DEFAULT NULL AFTER id")
        cur.execute(
            """
            UPDATE consent_audit_logs cal
            JOIN patients p ON cal.patient_id = p.id
            SET cal.hospital_id = p.hospital_id
            WHERE cal.hospital_id IS NULL
            """
        )
    if not _fk_exists(cur, "consent_audit_logs", "fk_consent_hospital"):
        cur.execute(
            """
            ALTER TABLE consent_audit_logs
            ADD CONSTRAINT fk_consent_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE RESTRICT
            """
        )

    # admin_audit_logs
    if not _column_exists(cur, "admin_audit_logs", "hospital_id"):
        cur.execute("ALTER TABLE admin_audit_logs ADD COLUMN hospital_id INT NULL DEFAULT NULL AFTER admin_id")
        cur.execute(
            """
            UPDATE admin_audit_logs aal
            JOIN admins a ON aal.admin_id = a.id
            SET aal.hospital_id = a.hospital_id
            WHERE aal.hospital_id IS NULL
            """
        )
    if not _fk_exists(cur, "admin_audit_logs", "fk_admin_audit_hospital"):
        cur.execute(
            """
            ALTER TABLE admin_audit_logs
            ADD CONSTRAINT fk_admin_audit_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE SET NULL
            """
        )
