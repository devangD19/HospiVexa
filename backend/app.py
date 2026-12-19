from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from config.settings import Config
from routes.analytics_routes import analytics_bp
from routes.auth_routes import auth_bp
from routes.campaign_routes import campaign_bp
from routes.patient_routes import patient_bp
from routes.system_routes import system_bp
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


def create_app(start_scheduler=False):
    """Application factory creating and configuring the Flask instance."""
    app = Flask(__name__)
    app.config.from_object(Config)

    CORS(
        app,
        resources={r"/*": {"origins": Config.CORS_ORIGINS}},
        supports_credentials=True,
    )

    register_error_handlers(app)
    app.register_blueprint(system_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(patient_bp)
    app.register_blueprint(template_bp)
    app.register_blueprint(whatsapp_bp)
    app.register_blueprint(campaign_bp)
    app.register_blueprint(webhook_bp)
    app.register_blueprint(analytics_bp)

    if start_scheduler:
        start_background_scheduler(app)
    return app


app = create_app(start_scheduler=True)


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=Config.DEBUG,
    )
