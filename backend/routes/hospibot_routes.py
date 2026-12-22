from flask import Blueprint, g, jsonify, request

from config.settings import Config
from services.audit_service import log_admin_action
from services.auth_service import require_auth, require_platform_admin
from services.errors import APIError
from services.hospibot_provider import get_provider_status
from services.hospibot_rag_service import (
    delete_document,
    ingest_document,
    list_documents,
    update_document,
)
from services.hospibot_service import (
    ask_hospibot,
    delete_conversation,
    get_conversation_detail,
    get_suggested_questions,
    list_conversations,
    purge_expired_conversations,
)
from services.rate_limiter import rate_limit

hospibot_bp = Blueprint("hospibot", __name__, url_prefix="/api/hospibot")


def _rate_key():
    admin = getattr(g, "current_admin", None)
    if isinstance(admin, dict) and admin.get("id"):
        return f"user:{admin['id']}"
    return request.remote_addr or "unknown"


@hospibot_bp.route("/status", methods=["GET"])
@require_auth()
def hospibot_status():
    """Return safe HospiBot provider status and role-appropriate suggested questions."""
    return jsonify({
        "provider_status": get_provider_status(),
        "suggested_questions": get_suggested_questions(g.current_admin.get("role")),
        "can_manage_knowledge": g.current_admin.get("role") in {"super_admin", "admin"},
    }), 200


@hospibot_bp.route("/chat", methods=["POST"])
@require_auth()
@rate_limit("hospibot_chat", Config.HOSPIBOT_RATE_LIMIT_MAX, Config.HOSPIBOT_RATE_LIMIT_WINDOW_SECONDS, key_func=_rate_key)
def hospibot_chat():
    """Submit a chat message to HospiBot with strict RBAC, RAG, guardrails, and persistence."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    conv_id = data.get("conversation_id")
    if conv_id is not None:
        try:
            conv_id = int(conv_id)
        except (TypeError, ValueError) as exc:
            raise APIError("conversation_id must be an integer.", 400) from exc

    # Never trust hospital_id supplied in request body — always use authenticated g.hospital_id
    result = ask_hospibot(
        admin=g.current_admin,
        hospital_id=g.hospital_id,
        raw_message=data.get("message"),
        conversation_id=conv_id,
    )
    return jsonify(result), 200


@hospibot_bp.route("/conversations", methods=["GET"])
@require_auth()
def hospibot_list_conversations():
    """List strictly the authenticated user's own HospiBot conversations."""
    return jsonify({"conversations": list_conversations(g.current_admin["id"], g.hospital_id)}), 200


@hospibot_bp.route("/conversations/<int:conv_id>", methods=["GET"])
@require_auth()
def hospibot_get_conversation(conv_id):
    """Fetch messages for one conversation strictly owned by the authenticated user."""
    return jsonify(get_conversation_detail(g.current_admin["id"], g.hospital_id, conv_id)), 200


@hospibot_bp.route("/conversations/<int:conv_id>", methods=["DELETE"])
@require_auth()
def hospibot_delete_conversation(conv_id):
    """Delete one conversation strictly owned by the authenticated user."""
    delete_conversation(g.current_admin["id"], g.hospital_id, conv_id)
    return jsonify({"message": "Conversation deleted."}), 200


@hospibot_bp.route("/knowledge", methods=["GET"])
@require_auth()
def hospibot_list_knowledge():
    """List global system docs plus the caller hospital's private docs."""
    is_platform = g.current_admin.get("role") == "super_admin" and g.hospital_id is None
    docs = list_documents(g.hospital_id, is_platform_admin=is_platform)
    return jsonify({"documents": docs}), 200


@hospibot_bp.route("/knowledge", methods=["POST"])
@require_auth(roles=["super_admin", "admin"])
def hospibot_add_knowledge():
    """Add a global doc (Platform Admin) or private hospital SOP doc (Hospital Admin)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    is_platform = g.current_admin.get("role") == "super_admin" and g.hospital_id is None
    target_hospital_id = None if is_platform else g.hospital_id
    doc = ingest_document(
        hospital_id=target_hospital_id,
        title=data.get("title"),
        category=data.get("category") or ("guide" if is_platform else "hospital_sop"),
        content=data.get("content"),
        created_by=g.current_admin["id"],
        is_system=False,
    )
    log_admin_action(
        g.current_admin["id"],
        "hospibot.knowledge_added",
        resource_type="hospibot_document",
        resource_id=doc["id"],
        details={"title": doc["title"], "category": doc["category"]},
    )
    return jsonify({"message": "Knowledge-base document indexed.", "document": doc}), 201


@hospibot_bp.route("/knowledge/<int:doc_id>", methods=["PUT"])
@require_auth(roles=["super_admin", "admin"])
def hospibot_edit_knowledge(doc_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    is_platform = g.current_admin.get("role") == "super_admin" and g.hospital_id is None
    doc = update_document(g.hospital_id, is_platform, doc_id, data)
    return jsonify({"message": "Knowledge-base document updated.", "document": doc}), 200


@hospibot_bp.route("/knowledge/<int:doc_id>", methods=["DELETE"])
@require_auth(roles=["super_admin", "admin"])
def hospibot_remove_knowledge(doc_id):
    is_platform = g.current_admin.get("role") == "super_admin" and g.hospital_id is None
    delete_document(g.hospital_id, is_platform, doc_id)
    log_admin_action(
        g.current_admin["id"],
        "hospibot.knowledge_deleted",
        resource_type="hospibot_document",
        resource_id=doc_id,
    )
    return jsonify({"message": "Knowledge-base document deleted."}), 200


@hospibot_bp.route("/conversations/purge-expired", methods=["POST"])
@require_platform_admin()
def hospibot_purge_expired():
    """Enforce controlled retention by purging expired conversations."""
    deleted = purge_expired_conversations(Config.HOSPIBOT_RETENTION_DAYS)
    log_admin_action(
        g.current_admin["id"],
        "hospibot.conversations_purged",
        resource_type="hospibot_conversation",
        details={"deleted_count": deleted, "retention_days": Config.HOSPIBOT_RETENTION_DAYS},
    )
    return jsonify({"deleted_count": deleted, "retention_days": Config.HOSPIBOT_RETENTION_DAYS}), 200
