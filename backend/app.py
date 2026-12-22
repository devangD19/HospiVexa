import logging
import os

from flask import Flask, jsonify, request
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from config.settings import Config
from routes.analytics_routes import analytics_bp
from routes.auth_routes import auth_bp
from routes.campaign_routes import campaign_bp
from routes.hospibot_routes import hospibot_bp
from routes.hospital_routes import hospital_bp
from routes.legal_routes import legal_bp
from routes.patient_routes import patient_bp
from routes.platform_routes import platform_bp
from routes.segment_routes import segment_bp
from routes.system_routes import system_bp
from routes.template_library_routes import template_library_bp
from routes.template_routes import template_bp
from routes.webhook_routes import webhook_bp
from routes.whatsapp_routes import whatsapp_bp
from services.errors import APIError
from services.scheduler_service import start_background_scheduler


def register_error_handlers(app):
    """Register uniform JSON error handlers across all routes."""

    @app.errorhandler(APIError)
    def handle_api_error(error):
        payload = {"error": error.message, "status_code": error.status_code}
        if error.details is not None:
            payload["details"] = error.details
        return jsonify(payload), error.status_code

    @app.errorhandler(HTTPException)
    def handle_http_exception(error):
        return jsonify({
            "error": error.description,
            "status_code": error.code,
        }), error.code

    @app.errorhandler(Exception)
    def handle_unexpected_error(error):
        app.logger.exception("Unhandled server error: %s", error)
        return jsonify({
            "error": "An unexpected internal server error occurred.",
            "status_code": 500,
        }), 500


def register_security_headers(app):
    """Attach baseline HTTP security headers to every response."""

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        if Config.is_production(app.config):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response


def create_app(start_scheduler=False, config_overrides=None):
    """Application factory creating and configuring the Flask instance."""
    log_level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    log_level = getattr(logging, log_level_name, logging.INFO)
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=log_level,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )

    app = Flask(__name__)
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)

    Config.validate_runtime_config(app.config)

    CORS(
        app,
        resources={r"/*": {"origins": app.config["CORS_ORIGINS"]}},
        supports_credentials=True,
    )

    register_error_handlers(app)
    register_security_headers(app)
    app.register_blueprint(system_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(patient_bp)
    app.register_blueprint(segment_bp)
    app.register_blueprint(template_bp)
    app.register_blueprint(template_library_bp)
    app.register_blueprint(whatsapp_bp)
    app.register_blueprint(campaign_bp)
    app.register_blueprint(hospibot_bp)
    app.register_blueprint(hospital_bp)
    app.register_blueprint(platform_bp)
    app.register_blueprint(legal_bp)
    app.register_blueprint(webhook_bp)
    app.register_blueprint(analytics_bp)

    if start_scheduler:
        start_background_scheduler(app)
    return app


app = create_app(start_scheduler=Config.ENABLE_EMBEDDED_SCHEDULER)


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=bool(app.config.get("DEBUG", False)),
    )
