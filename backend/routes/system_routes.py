from flask import Blueprint, jsonify
from config.settings import Config
from database.db import get_db_connection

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
    """Verify application and MySQL database connectivity."""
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
    except Exception as exc:
        return jsonify({
            "status": "unhealthy",
            "database": "error",
            "error": str(exc),
            "application": Config.APP_NAME,
        }), 500
    finally:
        if connection is not None and connection.is_connected():
            connection.close()


@system_bp.route("/api/info", methods=["GET"])
def api_info():
    """Return non-sensitive platform capabilities and integration readiness."""
    return jsonify({
        "application": Config.APP_NAME,
        "version": Config.API_VERSION,
        "whatsapp_api_version": Config.WHATSAPP_API_VERSION,
        "whatsapp_configured": Config.is_whatsapp_configured(),
    }), 200
