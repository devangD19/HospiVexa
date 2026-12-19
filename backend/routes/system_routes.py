import logging
from flask import Blueprint, jsonify
from config.settings import Config
from database.db import get_db_connection

logger = logging.getLogger(__name__)
system_bp = Blueprint("system", __name__)


@system_bp.route("/", methods=["GET"])
def home():
    return jsonify({
        "message": Config.APP_NAME + " API",
        "status": "Running",
        "version": Config.API_VERSION,
    }), 200


@system_bp.route("/health", methods=["GET"])
def health():
    """Verify application and MySQL database connectivity without leaking internals."""
    connection = None
    try:
        connection = get_db_connection()
        if connection.is_connected():
            return jsonify({
                "status": "healthy",
                "database": "connected",
                "application": Config.APP_NAME,
            }), 200
        return jsonify({
            "status": "unhealthy",
            "database": "disconnected",
            "application": Config.APP_NAME,
        }), 503
    except Exception:
        logger.exception("Health check database connectivity error")
        return jsonify({
            "status": "unhealthy",
            "database": "unavailable",
            "application": Config.APP_NAME,
        }), 503
    finally:
        if connection is not None and connection.is_connected():
            connection.close()


@system_bp.route("/api/info", methods=["GET"])
def api_info():
    """Return non-sensitive platform capabilities and integration readiness."""
    from flask import current_app
    cfg = current_app.config
    return jsonify({
        "application": Config.APP_NAME,
        "version": Config.API_VERSION,
        "environment": Config.get_app_env(cfg),
        "demo_mode": Config.is_demo(cfg),
        "simulated_whatsapp": Config.is_simulated_whatsapp(cfg),
        "email_configured": Config.is_email_configured(cfg),
        "local_email_preview_enabled": Config.is_local_email_preview_enabled(cfg),
        "whatsapp_api_version": Config.WHATSAPP_API_VERSION,
        "whatsapp_configured": Config.is_whatsapp_configured(),
        "webhook_signature_configured": bool(Config.WHATSAPP_APP_SECRET),
    }), 200
