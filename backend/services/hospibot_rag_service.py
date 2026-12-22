"""MySQL-backed tenant-isolated RAG knowledge base service for HospiBot."""

import json
import re
from database.db import db_cursor
from services.errors import APIError
from services.hospibot_provider import cosine_similarity, embed_text, local_embed

_ALLOWED_CATEGORIES = {"guide", "faq", "policy", "troubleshooting", "hospital_sop"}
_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "how", "what", "why",
    "are", "can", "you", "your", "our", "does", "have", "about", "into", "when",
}

_SECRET_PATTERNS = [
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"(sk-[A-Za-z0-9]{16,})"), "[REDACTED_API_KEY]"),
    (re.compile(r"(EAA[A-Za-z0-9]{20,})"), "[REDACTED_TOKEN]"),
    (re.compile(r"(?i)(password|otp|app_secret|access_token|api_key)\s*[:=]\s*['\"]?[^\s'\";,]+"), r"\1=[REDACTED]"),
]


def redact_sensitive_text(text):
    """Strip common credentials, tokens, OTPs, and secret assignments before storage or LLM dispatch."""
    cleaned = str(text or "")
    for pattern, repl in _SECRET_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


def chunk_text(text, chunk_size=520, overlap=60):
    """Split text cleanly along line/paragraph boundaries into retrievable chunks."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    chunks = []
    buf = []
    cur_len = 0
    for ln in lines:
        if cur_len + len(ln) > chunk_size and buf:
            joined = "\n".join(buf)
            chunks.append(joined)
            carry = joined[-overlap:] if overlap > 0 and len(joined) > overlap else ""
            buf = [ln] if not carry else [carry, ln]
            cur_len = sum(len(x) + 1 for x in buf)
        else:
            buf.append(ln)
            cur_len += len(ln) + 1
    if buf:
        chunks.append("\n".join(buf))
    return chunks or ([text.strip()] if (text or "").strip() else [])


def _keywords(text):
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(tok) >= 3 and tok not in _STOPWORDS
    }


def list_documents(hospital_id, is_platform_admin=False):
    """Return global system docs plus strictly the caller hospital's private docs."""
    with db_cursor() as cur:
        if is_platform_admin:
            cur.execute(
                """
                SELECT id, hospital_id, title, category, is_system, created_at, updated_at,
                       CHAR_LENGTH(content) AS content_length
                FROM hospibot_documents
                WHERE hospital_id IS NULL
                ORDER BY is_system DESC, id DESC
                """
            )
        else:
            cur.execute(
                """
                SELECT id, hospital_id, title, category, is_system, created_at, updated_at,
                       CHAR_LENGTH(content) AS content_length
                FROM hospibot_documents
                WHERE hospital_id IS NULL OR hospital_id = %s
                ORDER BY is_system DESC, id DESC
                """,
                (hospital_id,),
            )
        return cur.fetchall()


def ingest_document(hospital_id, title, category, content, created_by, is_system=False):
    """Store a redacted knowledge-base document and index its chunk embeddings in MySQL."""
    clean_title = (title or "").strip()[:180]
    clean_cat = (category or "guide").strip().lower()
    if clean_cat not in _ALLOWED_CATEGORIES:
        raise APIError(
            f"Invalid category '{category}'. Allowed: {', '.join(sorted(_ALLOWED_CATEGORIES))}.",
            400,
        )
    clean_content = redact_sensitive_text((content or "").strip())
    if not clean_title or not clean_content:
        raise APIError("Document title and content are required.", 400)
    if len(clean_content) > 50000:
        raise APIError("Document content exceeds the 50,000 character limit.", 400)

    chunks = chunk_text(clean_content)
    indexed = []
    for ch in chunks:
        vec, model_name = embed_text(f"{clean_title} {ch}")
        indexed.append((ch, json.dumps(vec), model_name))

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO hospibot_documents (hospital_id, title, category, content, is_system, created_by)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (hospital_id, clean_title, clean_cat, clean_content, bool(is_system), created_by),
        )
        doc_id = cur.lastrowid
        for idx, (ch_text, emb_json, model_name) in enumerate(indexed):
            cur.execute(
                """
                INSERT INTO hospibot_chunks (document_id, hospital_id, chunk_index, chunk_text, embedding_json, embedding_model)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (doc_id, hospital_id, idx, ch_text, emb_json, model_name),
            )
    return {
        "id": doc_id,
        "hospital_id": hospital_id,
        "title": clean_title,
        "category": clean_cat,
        "is_system": bool(is_system),
        "chunk_count": len(indexed),
    }


def update_document(hospital_id, is_platform_admin, doc_id, data):
    """Update a knowledge-base document strictly within the caller's authority scope."""
    with db_cursor() as cur:
        cur.execute("SELECT * FROM hospibot_documents WHERE id = %s LIMIT 1", (doc_id,))
        doc = cur.fetchone()
    if not doc:
        raise APIError("Knowledge-base document not found.", 404)
    if is_platform_admin:
        if doc["hospital_id"] is not None:
            raise APIError("Platform Admin cannot modify private hospital documents.", 403)
    else:
        if doc["hospital_id"] != hospital_id or doc["is_system"]:
            raise APIError("You can only modify your own hospital's knowledge-base documents.", 403)

    title = (data.get("title") if "title" in data else doc["title"]).strip()[:180]
    category = (data.get("category") if "category" in data else doc["category"]).strip().lower()
    if category not in _ALLOWED_CATEGORIES:
        raise APIError("Invalid document category.", 400)
    content = redact_sensitive_text((data.get("content") if "content" in data else doc["content"]).strip())
    if not title or not content:
        raise APIError("Document title and content cannot be empty.", 400)

    chunks = chunk_text(content)
    indexed = []
    for ch in chunks:
        vec, model_name = embed_text(f"{title} {ch}")
        indexed.append((ch, json.dumps(vec), model_name))

    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE hospibot_documents SET title = %s, category = %s, content = %s WHERE id = %s",
            (title, category, content, doc_id),
        )
        cur.execute("DELETE FROM hospibot_chunks WHERE document_id = %s", (doc_id,))
        for idx, (ch_text, emb_json, model_name) in enumerate(indexed):
            cur.execute(
                """
                INSERT INTO hospibot_chunks (document_id, hospital_id, chunk_index, chunk_text, embedding_json, embedding_model)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (doc_id, doc["hospital_id"], idx, ch_text, emb_json, model_name),
            )
    return {"id": doc_id, "title": title, "category": category, "chunk_count": len(indexed)}


def delete_document(hospital_id, is_platform_admin, doc_id):
    """Delete a knowledge-base document strictly within the caller's authority scope."""
    with db_cursor() as cur:
        cur.execute("SELECT id, hospital_id, is_system FROM hospibot_documents WHERE id = %s LIMIT 1", (doc_id,))
        doc = cur.fetchone()
    if not doc:
        raise APIError("Knowledge-base document not found.", 404)
    if is_platform_admin:
        if doc["hospital_id"] is not None:
            raise APIError("Platform Admin cannot delete private hospital documents.", 403)
    else:
        if doc["hospital_id"] != hospital_id or doc["is_system"]:
            raise APIError("You can only delete your own hospital's knowledge-base documents.", 403)

    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM hospibot_documents WHERE id = %s", (doc_id,))


def retrieve_relevant_chunks(query, hospital_id=None, is_platform_admin=False, top_k=4):
    """Hybrid semantic + keyword retrieval strictly isolated to allowed tenant scope."""
    with db_cursor() as cur:
        if is_platform_admin:
            cur.execute(
                """
                SELECT c.document_id, c.chunk_text, c.embedding_json, c.embedding_model,
                       d.title, d.category, d.hospital_id
                FROM hospibot_chunks c
                JOIN hospibot_documents d ON c.document_id = d.id
                WHERE c.hospital_id IS NULL
                LIMIT 400
                """
            )
        else:
            cur.execute(
                """
                SELECT c.document_id, c.chunk_text, c.embedding_json, c.embedding_model,
                       d.title, d.category, d.hospital_id
                FROM hospibot_chunks c
                JOIN hospibot_documents d ON c.document_id = d.id
                WHERE c.hospital_id IS NULL OR c.hospital_id = %s
                LIMIT 400
                """,
                (hospital_id,),
            )
        rows = cur.fetchall()

    if not rows:
        return []

    q_vec_ext, q_model = embed_text(query)
    q_vec_local = local_embed(query)
    q_kw = _keywords(query)
    scored = []

    for row in rows:
        emb = []
        if row["embedding_json"]:
            try:
                emb = json.loads(row["embedding_json"]) if isinstance(row["embedding_json"], str) else row["embedding_json"]
            except Exception:
                emb = []
        if row.get("embedding_model") == q_model and q_model != "local_hash_v1":
            sem_score = cosine_similarity(q_vec_ext, emb)
        elif row.get("embedding_model") == "local_hash_v1":
            sem_score = cosine_similarity(q_vec_local, emb)
        else:
            sem_score = cosine_similarity(q_vec_local, local_embed(f"{row['title']} {row['chunk_text']}"))

        doc_kw = _keywords(f"{row['title']} {row['chunk_text']}")
        kw_score = (len(q_kw & doc_kw) / len(q_kw)) if q_kw else 0.0
        combined = round((0.45 * max(0.0, sem_score)) + (0.55 * kw_score), 4)
        if combined >= 0.14:
            scored.append({
                "document_id": row["document_id"],
                "title": row["title"],
                "category": row["category"],
                "scope": "hospital" if row["hospital_id"] is not None else "platform",
                "chunk_text": row["chunk_text"],
                "score": combined,
            })

    scored.sort(key=lambda x: x["score"], reverse=True)
    # Deduplicate by document_id while preserving highest-scoring excerpt
    deduped = []
    seen = set()
    for item in scored:
        if item["document_id"] in seen:
            continue
        seen.add(item["document_id"])
        deduped.append(item)
        if len(deduped) >= top_k:
            break
    return deduped
