-- Migration 001: Baseline Hospital WhatsApp Campaign Schema
-- Idempotent creation of the 7 core tables (safe on existing databases).

CREATE TABLE IF NOT EXISTS admins (
    id INT AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(120) NOT NULL,
    email VARCHAR(190) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('super_admin', 'admin', 'staff') NOT NULL DEFAULT 'admin',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_admins_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS patients (
    id INT AUTO_INCREMENT PRIMARY KEY,
    patient_code VARCHAR(50) NULL,
    full_name VARCHAR(120) NOT NULL,
    phone_number VARCHAR(20) NOT NULL,
    preferred_language VARCHAR(20) NOT NULL DEFAULT 'en',
    department VARCHAR(100) NULL,
    tags VARCHAR(255) NULL,
    consent_status ENUM('opted_in', 'opted_out', 'pending') NOT NULL DEFAULT 'pending',
    consent_updated_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
    opt_out_reason VARCHAR(255) NULL,
    notes VARCHAR(500) NULL,
    created_by INT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_patients_phone (phone_number),
    UNIQUE KEY uq_patients_code (patient_code),
    INDEX idx_patients_consent (consent_status),
    INDEX idx_patients_department (department),
    INDEX idx_patients_name (full_name),
    CONSTRAINT fk_patients_created_by
        FOREIGN KEY (created_by) REFERENCES admins(id)
        ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS whatsapp_templates (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    category ENUM('UTILITY', 'MARKETING', 'AUTHENTICATION') NOT NULL DEFAULT 'UTILITY',
    language_code VARCHAR(20) NOT NULL DEFAULT 'en',
    header_text VARCHAR(255) NULL,
    body_text TEXT NOT NULL,
    footer_text VARCHAR(120) NULL,
    variable_count INT NOT NULL DEFAULT 0,
    meta_template_id VARCHAR(100) NULL,
    approval_status ENUM('APPROVED', 'PENDING', 'REJECTED', 'DRAFT') NOT NULL DEFAULT 'DRAFT',
    created_by INT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_template_name_lang (name, language_code),
    INDEX idx_templates_status (approval_status),
    CONSTRAINT fk_templates_created_by
        FOREIGN KEY (created_by) REFERENCES admins(id)
        ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS campaigns (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(160) NOT NULL,
    description TEXT NULL,
    template_id INT NOT NULL,
    target_department VARCHAR(100) NULL,
    target_tag VARCHAR(100) NULL,
    template_variables_json JSON NULL,
    status ENUM('draft', 'scheduled', 'running', 'completed', 'paused', 'cancelled', 'failed') NOT NULL DEFAULT 'draft',
    scheduled_at DATETIME NULL,
    started_at DATETIME NULL,
    completed_at DATETIME NULL,
    total_recipients INT NOT NULL DEFAULT 0,
    sent_count INT NOT NULL DEFAULT 0,
    delivered_count INT NOT NULL DEFAULT 0,
    read_count INT NOT NULL DEFAULT 0,
    failed_count INT NOT NULL DEFAULT 0,
    created_by INT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_campaigns_status (status),
    INDEX idx_campaigns_scheduled_at (scheduled_at),
    CONSTRAINT fk_campaigns_template
        FOREIGN KEY (template_id) REFERENCES whatsapp_templates(id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_campaigns_created_by
        FOREIGN KEY (created_by) REFERENCES admins(id)
        ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS campaign_recipients (
    id INT AUTO_INCREMENT PRIMARY KEY,
    campaign_id INT NOT NULL,
    patient_id INT NOT NULL,
    phone_number VARCHAR(20) NOT NULL,
    rendered_variables_json JSON NULL,
    whatsapp_message_id VARCHAR(190) NULL,
    delivery_status ENUM('pending', 'queued', 'sent', 'delivered', 'read', 'failed', 'skipped_opt_out') NOT NULL DEFAULT 'pending',
    error_code VARCHAR(50) NULL,
    error_message VARCHAR(500) NULL,
    sent_at DATETIME NULL,
    delivered_at DATETIME NULL,
    read_at DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_campaign_patient (campaign_id, patient_id),
    INDEX idx_recipients_wamid (whatsapp_message_id),
    INDEX idx_recipients_status (delivery_status),
    INDEX idx_recipients_campaign (campaign_id),
    CONSTRAINT fk_recipients_campaign
        FOREIGN KEY (campaign_id) REFERENCES campaigns(id)
        ON DELETE CASCADE,
    CONSTRAINT fk_recipients_patient
        FOREIGN KEY (patient_id) REFERENCES patients(id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS message_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    campaign_id INT NULL,
    recipient_id INT NULL,
    patient_id INT NULL,
    whatsapp_message_id VARCHAR(190) NULL,
    direction ENUM('outbound', 'inbound', 'webhook_status') NOT NULL,
    event_type VARCHAR(50) NOT NULL,
    status VARCHAR(50) NULL,
    payload_json JSON NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_msg_logs_wamid (whatsapp_message_id),
    INDEX idx_msg_logs_campaign (campaign_id),
    INDEX idx_msg_logs_created_at (created_at),
    CONSTRAINT fk_msg_logs_campaign
        FOREIGN KEY (campaign_id) REFERENCES campaigns(id)
        ON DELETE SET NULL,
    CONSTRAINT fk_msg_logs_recipient
        FOREIGN KEY (recipient_id) REFERENCES campaign_recipients(id)
        ON DELETE SET NULL,
    CONSTRAINT fk_msg_logs_patient
        FOREIGN KEY (patient_id) REFERENCES patients(id)
        ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS consent_audit_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    patient_id INT NOT NULL,
    previous_status ENUM('opted_in', 'opted_out', 'pending') NULL,
    new_status ENUM('opted_in', 'opted_out', 'pending') NOT NULL,
    source ENUM('admin_ui', 'csv_import', 'whatsapp_webhook', 'api') NOT NULL DEFAULT 'admin_ui',
    reason VARCHAR(255) NULL,
    changed_by INT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_consent_patient (patient_id),
    CONSTRAINT fk_consent_patient
        FOREIGN KEY (patient_id) REFERENCES patients(id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_consent_changed_by
        FOREIGN KEY (changed_by) REFERENCES admins(id)
        ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
