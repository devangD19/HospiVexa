"""Versioned legal documents and immutable acceptance tracking."""

from database.db import db_cursor
from services.errors import APIError

ALLOWED_LEGAL_TYPES = {
    "terms_of_service",
    "privacy_policy",
    "hospital_responsibility_policy",
}


def list_active_legal_documents():
    """Return active legal documents (latest active version per type)."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, document_type, version, title, content, is_draft, created_at
            FROM legal_documents
            WHERE is_active = TRUE
            ORDER BY id ASC
            """
        )
        return cur.fetchall()


def get_active_legal_document(document_type):
    if document_type not in ALLOWED_LEGAL_TYPES:
        raise APIError("Unknown legal document type.", 404)
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, document_type, version, title, content, is_draft, created_at
            FROM legal_documents
            WHERE document_type = %s AND is_active = TRUE
            ORDER BY id DESC
            LIMIT 1
            """,
            (document_type,),
        )
        doc = cur.fetchone()
    if not doc:
        raise APIError("Legal document not found.", 404)
    return doc


def record_legal_acceptance(cur, user_id, hospital_id, document_type, document_version, ip_address=None):
    """Append an immutable legal acceptance row using the caller's DB cursor."""
    cur.execute(
        """
        INSERT INTO legal_acceptances
            (user_id, hospital_id, document_type, document_version, ip_address)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (user_id, hospital_id, document_type, document_version, (ip_address or None)),
    )


def accept_legal_document(user_id, hospital_id, document_type, ip_address=None):
    """Record acceptance of the currently active version of a legal document."""
    doc = get_active_legal_document(document_type)
    with db_cursor(commit=True) as cur:
        record_legal_acceptance(
            cur,
            user_id=user_id,
            hospital_id=hospital_id,
            document_type=doc["document_type"],
            document_version=doc["version"],
            ip_address=ip_address,
        )
    return {
        "document_type": doc["document_type"],
        "document_version": doc["version"],
        "title": doc["title"],
    }


def list_user_acceptances(user_id, hospital_id=None):
    """Return legal acceptance records for a user (optionally scoped to a hospital)."""
    with db_cursor() as cur:
        if hospital_id is not None:
            cur.execute(
                """
                SELECT id, user_id, hospital_id, document_type, document_version, accepted_at
                FROM legal_acceptances
                WHERE user_id = %s AND hospital_id = %s
                ORDER BY id DESC
                """,
                (user_id, hospital_id),
            )
        else:
            cur.execute(
                """
                SELECT id, user_id, hospital_id, document_type, document_version, accepted_at
                FROM legal_acceptances
                WHERE user_id = %s
                ORDER BY id DESC
                """,
                (user_id,),
            )
        return cur.fetchall()
