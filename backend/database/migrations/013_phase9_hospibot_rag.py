"""Migration 013: Phase 9 — HospiBot RAG knowledge base, vector chunks, and user-scoped conversations.

Strictly additive and reversible. Seeds baseline Hospivexa product documentation idempotently.
"""

import hashlib
import json
import math
import re

_BUILTIN_DOCS = [
    (
        "Getting Started & Hospital Onboarding",
        "guide",
        """Hospivexa is a self-service multi-hospital SaaS platform for hospital-to-patient WhatsApp communication.
After registering your hospital account, verify your email address using the verification link sent by email (or Local Email Preview in demo mode).
Next, complete the Hospital Profile and Authorized Representative details, and upload applicable registration documents (or check Documents Not Applicable if none apply).
Your hospital workspace activates automatically once email verification and required setup steps are completed — no manual Platform Admin approval is required.
Suspended or rejected accounts remain restricted as a platform safety control.""",
    ),
    (
        "Patient Contacts & WhatsApp Subscription (Opt-In / STOP / START)",
        "guide",
        """To add a patient contact, open Patient Contacts in the sidebar and click Add Patient, or use CSV Import for bulk uploads.
Hospivexa uses a simple two-state WhatsApp messaging preference: Subscribed or Unsubscribed.
New contacts default to Unsubscribed until explicit opt-in permission is recorded from an authorized channel.
Having a patient's phone number does NOT automatically make them eligible for campaigns.
Patients who reply STOP, UNSUBSCRIBE, OPT OUT, or OPT-OUT to your WhatsApp number are automatically marked Unsubscribed via the Meta webhook and immediately excluded from all future campaigns.
Patients who explicitly reply START, SUBSCRIBE, OPT IN, or OPT-IN can be re-subscribed automatically.
Ordinary messages never automatically resubscribe an unsubscribed patient.
Campaign dispatch always rechecks subscription status immediately before sending every message.""",
    ),
    (
        "Message Templates & Central Platform Template Library",
        "guide",
        """To manage templates, open Message Templates in the sidebar.
Hospivexa supports two template levels: your private Hospital Templates and the shared Platform Template Library.
To copy a template from the Platform Library, switch to the Platform Library tab, preview any published template, and click Copy to My Templates.
Copying creates an independent template inside your own hospital workspace that you can customize without affecting the original platform template or any other hospital.
Local drafts are NOT approved by Meta. Only active APPROVED Meta templates can be dispatched in campaigns.
Hospital Staff cannot create, edit, or archive message templates.""",
    ),
    (
        "WhatsApp Business Cloud API Setup & Troubleshooting",
        "troubleshooting",
        """To check or configure your WhatsApp connection, Hospital Admins can open WhatsApp Setup in the sidebar.
Enter your WhatsApp Business Account ID (WABA ID), Phone Number ID, System User Access Token, Meta App Secret, and Webhook Verify Token.
All credentials are encrypted at rest using Fernet (AES + HMAC) and are never returned by the API or stored in browser storage.
Saving credentials sets status to Verification Required — it does NOT mark the connection as Connected.
Click Verify Connection to run a read-only check against Meta Graph API for both your Phone Number ID and WABA ID.
Common connection errors:
- Token Expired / Invalid (HTTP 401 / Meta error 190): Generate a new permanent System User token in Meta Business Manager and re-verify.
- Missing Permissions (HTTP 403 / error 200): Ensure the token grants whatsapp_business_management and whatsapp_business_messaging.
- Invalid Phone Number ID or WABA ID (error 100): Verify the numeric IDs from Meta Developer App settings.
- Webhook signatures failing: Confirm the Meta App Secret matches your Meta app so X-Hub-Signature-256 validates cleanly.
In DEMO mode, live Meta verification and live test message delivery are intentionally disabled.""",
    ),
    (
        "Creating, Scheduling, Pausing, Cancelling & Retrying Campaigns",
        "guide",
        """To create a WhatsApp campaign, open Campaigns in the sidebar and follow the workflow:
1. Enter Campaign Name, Category, and optional Description.
2. Select an active APPROVED WhatsApp template and map dynamic variables such as {{1}} to patient fields.
3. Choose target recipients via a saved Segment or Department/Tag filters.
4. Click Check Eligibility Summary to review total selected, eligible subscribed recipients, and excluded counts (unsubscribed, pending consent, archived, invalid phone).
5. Save as Draft (optional future schedule time in your hospital timezone) and approve before dispatch.
Lifecycle controls:
- Edit: Allowed only while the campaign is in Draft or Pending Approval.
- Duplicate: Creates a fresh draft copy without duplicating the schedule.
- Pause: Stops workers from claiming any further queued jobs immediately.
- Resume: Restores a paused campaign to Approved or Scheduled.
- Cancel: Stops remaining unsent queued messages while preserving sends already accepted by Meta.
- Retry Failed: Re-queues eligible temporary failures after rechecking subscription and template approval; permanent errors and unsubscribed patients are skipped.
- Uncertain (Ambiguous Timeout): A read timeout after a request may have reached Meta is NOT blindly retried automatically to avoid duplicate messages. Verify logs before retrying.""",
    ),
    (
        "Understanding Campaign Metrics: Accepted vs Delivered vs Read vs Simulated",
        "faq",
        """Hospivexa strictly distinguishes message lifecycle stages:
- Accepted (Sent): Meta Cloud API returned HTTP 200/201 accepting the request. Acceptance does NOT guarantee the patient's phone received the message.
- Delivered: Confirmed asynchronously by a signed Meta webhook event indicating the message reached the recipient's device.
- Read: Confirmed by a Meta webhook read receipt.
- Failed: Rejected by Meta or failed before delivery. Permanent failures are not retried indefinitely.
- Uncertain: Read timeout occurred after sending the request to Meta; requires review before manual retry.
- Skipped: Excluded because the patient was unsubscribed, pending consent, archived, or had an invalid phone number.
- Cancelled: Stopped by campaign cancellation before dispatch.
- Simulated: Sent only inside DEMO mode. Simulated messages never call Meta and are NEVER counted as real Sent or Delivered messages.
When there is no valid denominator (for example, zero accepted messages), delivery rate is shown as unavailable (—) rather than a misleading percentage.""",
    ),
    (
        "Roles, Permissions & Multi-Hospital Security",
        "policy",
        """Hospivexa enforces strict multi-hospital tenant isolation and four backend-enforced roles:
- Platform Admin: Manages registered hospitals, platform template library, aggregate platform analytics, WhatsApp integration health metadata, and sanitized audit logs. Cannot access hospital patient records, message contents, or WhatsApp credentials.
- Hospital Admin: Full control of their own hospital workspace including profile, documents, staff accounts, patients, templates, WhatsApp setup, campaigns, analytics, and logs.
- Campaign Manager: Manages segments, templates, campaigns, scheduling, and campaign analytics within their hospital. Cannot manage staff roles or WhatsApp credentials.
- Hospital Staff: Can view, add, and update permitted patient contacts and record WhatsApp subscription preferences. Cannot launch campaigns, manage templates, configure WhatsApp, or manage staff.
Clinical boundary: Hospivexa and HospiBot are communication and operational tools, NOT medical diagnosis or treatment systems.""",
    ),
    (
        "HospiBot Frequently Asked Questions (FAQ)",
        "faq",
        """Q: Why are some messages failing in my campaign?
A: Common causes include invalid or expired Meta access tokens, missing template parameters, unsubscribed recipients (recorded as Skipped, not Failed), Meta rate limits (HTTP 429), or unapproved/archived templates. Open Campaigns -> Details and filter recipients by Failed to see safe failure reasons.
Q: Can HospiBot launch campaigns, delete patients, or change settings?
A: No. HospiBot is strictly read-only for operational safety. It answers questions, cites documentation, and summarizes authorized live metrics, but you must perform changes directly in the Hospivexa UI.
Q: Can HospiBot answer medical or diagnosis questions?
A: No. HospiBot is not a medical assistant and never gives diagnosis, prescription, or emergency medical advice. Please consult qualified healthcare professionals.
Q: Why does my delivery rate show — instead of 0%?
A: When zero messages have been accepted by Meta in the selected period, there is no valid denominator for a delivery percentage, so Hospivexa displays — honestly.""",
    ),
]


def _local_embed(text, dims=128):
    vec = [0.0] * dims
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    for tok in tokens:
        h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest()[:8], 16)
        vec[h % dims] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def _chunk_text(text, chunk_size=520):
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    chunks = []
    buf = []
    cur_len = 0
    for ln in lines:
        if cur_len + len(ln) > chunk_size and buf:
            chunks.append("\n".join(buf))
            buf = [ln]
            cur_len = len(ln)
        else:
            buf.append(ln)
            cur_len += len(ln) + 1
    if buf:
        chunks.append("\n".join(buf))
    return chunks


def upgrade(cur):
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospibot_documents (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NULL,
            title VARCHAR(180) NOT NULL,
            category VARCHAR(60) NOT NULL DEFAULT 'guide',
            content MEDIUMTEXT NOT NULL,
            is_system BOOLEAN NOT NULL DEFAULT FALSE,
            created_by INT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX idx_hb_docs_hospital (hospital_id, category),
            CONSTRAINT fk_hb_docs_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_hb_docs_creator
                FOREIGN KEY (created_by) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospibot_chunks (
            id INT AUTO_INCREMENT PRIMARY KEY,
            document_id INT NOT NULL,
            hospital_id INT NULL,
            chunk_index INT NOT NULL,
            chunk_text TEXT NOT NULL,
            embedding_json JSON NULL,
            embedding_model VARCHAR(100) NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_hb_chunks_scope (hospital_id, document_id),
            CONSTRAINT fk_hb_chunks_doc
                FOREIGN KEY (document_id) REFERENCES hospibot_documents(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospibot_conversations (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NULL,
            user_id INT NOT NULL,
            title VARCHAR(160) NOT NULL DEFAULT 'New Conversation',
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX idx_hb_conv_owner (user_id, hospital_id, updated_at),
            CONSTRAINT fk_hb_conv_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_hb_conv_user
                FOREIGN KEY (user_id) REFERENCES admins(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospibot_messages (
            id INT AUTO_INCREMENT PRIMARY KEY,
            conversation_id INT NOT NULL,
            hospital_id INT NULL,
            user_id INT NOT NULL,
            role ENUM('user', 'assistant') NOT NULL,
            content TEXT NOT NULL,
            sources_json JSON NULL,
            provider_used VARCHAR(60) NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_hb_msgs_conv (conversation_id, id),
            CONSTRAINT fk_hb_msgs_conv
                FOREIGN KEY (conversation_id) REFERENCES hospibot_conversations(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # Seed baseline Hospivexa docs idempotently
    for title, category, content in _BUILTIN_DOCS:
        cur.execute(
            "SELECT id FROM hospibot_documents WHERE hospital_id IS NULL AND title = %s LIMIT 1",
            (title,),
        )
        if cur.fetchone():
            continue
        cur.execute(
            """
            INSERT INTO hospibot_documents (hospital_id, title, category, content, is_system, created_by)
            VALUES (NULL, %s, %s, %s, TRUE, NULL)
            """,
            (title, category, content.strip()),
        )
        doc_id = cur.lastrowid
        for idx, chunk in enumerate(_chunk_text(content)):
            cur.execute(
                """
                INSERT INTO hospibot_chunks (document_id, hospital_id, chunk_index, chunk_text, embedding_json, embedding_model)
                VALUES (%s, NULL, %s, %s, %s, 'local_hash_v1')
                """,
                (doc_id, idx, chunk, json.dumps(_local_embed(f"{title} {chunk}"))),
            )


def downgrade(cur):
    for table in ("hospibot_messages", "hospibot_conversations", "hospibot_chunks", "hospibot_documents"):
        cur.execute(f"DROP TABLE IF EXISTS `{table}`")
