import logging
import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
_EXPLICIT_ENV_FILE = os.getenv("ENV_FILE", "").strip()
if _EXPLICIT_ENV_FILE:
    _candidate = Path(_EXPLICIT_ENV_FILE).expanduser()
    if _candidate.is_absolute() or _candidate.exists():
        ENV_PATH = _candidate.resolve()
    else:
        ENV_PATH = (BASE_DIR / _candidate).resolve()
else:
    ENV_PATH = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=False)

logger = logging.getLogger(__name__)

# Process-ephemeral CSPRNG fallback strictly for non-production environments.
# Production startup fails fast if SECRET_KEY or JWT_SECRET_KEY are absent.
_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(48)
_EPHEMERAL_DEV_JWT_SECRET = secrets.token_urlsafe(48)

_WEAK_SECRET_VALUES = {
    "",
    "changeme",
    "secret",
    "replace_with_a_long_random_secret_key",
    "replace_with_a_different_long_random_jwt_secret",
    "replace_with_demo_random_secret_key_min_32_chars",
    "replace_with_different_demo_jwt_secret_min_32_chars",
    "dev-only-hospital-whatsapp-campaign-secret-key-2026",
}


class Config:
    """Central application configuration loaded from environment variables."""

    APP_NAME = "Hospital WhatsApp Campaign Management System"
    API_VERSION = "1.1.0"

    FLASK_ENV = os.getenv("FLASK_ENV", "development").strip().lower()
    APP_ENV = os.getenv("APP_ENV", FLASK_ENV).strip().lower()
    DEBUG = os.getenv("FLASK_DEBUG", "false").strip().lower() == "true"
    SIMULATED_WHATSAPP_DISPATCH = (
        os.getenv("SIMULATED_WHATSAPP_DISPATCH", "false").strip().lower() == "true"
    )
    ENABLE_EMBEDDED_SCHEDULER = (
        os.getenv(
            "ENABLE_EMBEDDED_SCHEDULER",
            "false" if APP_ENV == "production" else "true",
        ).strip().lower()
        == "true"
    )
    DEMO_DB_NAME = os.getenv("DEMO_DB_NAME", "hospital_campaign_demo").strip()

    SECRET_KEY = os.getenv("SECRET_KEY", "").strip() or _EPHEMERAL_DEV_SECRET
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "").strip() or _EPHEMERAL_DEV_JWT_SECRET
    JWT_EXPIRATION_HOURS = int(os.getenv("JWT_EXPIRATION_HOURS", "24"))
    _USING_EPHEMERAL_SECRET = not bool(os.getenv("SECRET_KEY", "").strip())
    _USING_EPHEMERAL_JWT_SECRET = not bool(os.getenv("JWT_SECRET_KEY", "").strip())

    # Database settings
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_NAME = os.getenv("DB_NAME", "hospital_campaign")
    DB_USER = os.getenv("DB_USER", "")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_POOL_SIZE = max(1, min(int(os.getenv("DB_POOL_SIZE", "10")), 32))
    DB_POOL_NAME = os.getenv("DB_POOL_NAME", "hospivexa_pool")

    # CORS & upload limits
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if origin.strip()
    ]
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB CSV upload limit

    # Rate limiting (in-process sliding window)
    LOGIN_RATE_LIMIT_MAX = int(os.getenv("LOGIN_RATE_LIMIT_MAX", "10"))
    LOGIN_RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300"))
    REGISTER_RATE_LIMIT_MAX = int(os.getenv("REGISTER_RATE_LIMIT_MAX", "10"))
    REGISTER_RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("REGISTER_RATE_LIMIT_WINDOW_SECONDS", "600"))

    # Meta WhatsApp Business Cloud API settings
    WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v21.0")
    WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    WHATSAPP_BUSINESS_ACCOUNT_ID = os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "").strip()
    WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()
    WHATSAPP_WEBHOOK_VERIFY_TOKEN = os.getenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "").strip()
    WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "").strip()
    WHATSAPP_API_TIMEOUT_SECONDS = int(os.getenv("WHATSAPP_API_TIMEOUT_SECONDS", "15"))

    # Webhook safety: fail closed by default!
    # Unsigned webhooks are only accepted if explicitly opted in AND never in production.
    ALLOW_UNSIGNED_WEBHOOKS = os.getenv("ALLOW_UNSIGNED_WEBHOOKS", "false").strip().lower() == "true"

    # Explicit opt-out/opt-in keywords ("cancel" intentionally excluded to avoid appointment confusion)
    WEBHOOK_OPT_OUT_KEYWORDS = {
        kw.strip().lower()
        for kw in os.getenv(
            "WEBHOOK_OPT_OUT_KEYWORDS",
            "stop,unsubscribe,opt out,opt-out",
        ).split(",")
        if kw.strip()
    }
    WEBHOOK_OPT_IN_KEYWORDS = {
        kw.strip().lower()
        for kw in os.getenv(
            "WEBHOOK_OPT_IN_KEYWORDS",
            "start,subscribe,opt in,opt-in",
        ).split(",")
        if kw.strip()
    }

    # Campaign dispatch reliability
    CAMPAIGN_DISPATCH_MAX_RETRIES = max(0, min(int(os.getenv("CAMPAIGN_DISPATCH_MAX_RETRIES", "2")), 5))
    CAMPAIGN_DISPATCH_BACKOFF_SECONDS = float(os.getenv("CAMPAIGN_DISPATCH_BACKOFF_SECONDS", "0.5"))
    CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS = float(os.getenv("CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS", "0.02"))
    DISPATCH_JOB_MAX_ATTEMPTS = max(1, min(int(os.getenv("DISPATCH_JOB_MAX_ATTEMPTS", "3")), 6))
    DISPATCH_STALE_LOCK_SECONDS = max(30, int(os.getenv("DISPATCH_STALE_LOCK_SECONDS", "120")))

    # Credential encryption at rest (Fernet key; required in production)
    CREDENTIALS_ENCRYPTION_KEY = os.getenv("CREDENTIALS_ENCRYPTION_KEY", "").strip()
    _USING_EPHEMERAL_ENCRYPTION_KEY = not bool(CREDENTIALS_ENCRYPTION_KEY)

    # Private document storage (outside publicly served frontend directory)
    PRIVATE_STORAGE_DIR = Path(
        os.getenv("PRIVATE_STORAGE_DIR", str(BASE_DIR / "private_storage"))
    ).resolve()
    MAX_DOCUMENT_BYTES = int(os.getenv("MAX_DOCUMENT_BYTES", str(5 * 1024 * 1024)))

    # Optional SMTP Email Delivery (used for email verification & password resets)
    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = (os.getenv("SMTP_USERNAME") or os.getenv("SMTP_USER") or "").strip()
    # Backward-compatible alias for older .env files and services
    SMTP_USER = SMTP_USERNAME
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
    SMTP_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", "").strip()
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").strip().lower() == "true"
    APP_BASE_URL = os.getenv("APP_BASE_URL", "http://localhost:5173").rstrip("/")
    EMAIL_VERIFICATION_TTL_HOURS = int(os.getenv("EMAIL_VERIFICATION_TTL_HOURS", "24"))
    PASSWORD_RESET_TTL_MINUTES = int(os.getenv("PASSWORD_RESET_TTL_MINUTES", "30"))
    PASSWORD_RESET_OTP_TTL_MINUTES = int(os.getenv("PASSWORD_RESET_OTP_TTL_MINUTES", "5"))
    PASSWORD_RESET_OTP_MAX_ATTEMPTS = int(os.getenv("PASSWORD_RESET_OTP_MAX_ATTEMPTS", "5"))
    PASSWORD_RESET_OTP_RESEND_COOLDOWN_SECONDS = int(
        os.getenv("PASSWORD_RESET_OTP_RESEND_COOLDOWN_SECONDS", "60")
    )
    JWT_REMEMBER_ME_HOURS = int(os.getenv("JWT_REMEMBER_ME_HOURS", "168"))  # 7 days
    LOCAL_EMAIL_PREVIEW = (
        os.getenv(
            "LOCAL_EMAIL_PREVIEW",
            "false" if APP_ENV == "production" else "true",
        ).strip().lower()
        == "true"
    )
    LOCAL_MAILBOX_DIR = Path(
        os.getenv("LOCAL_MAILBOX_DIR", str(PRIVATE_STORAGE_DIR / "local_mailbox"))
    ).resolve()

    # HospiBot RAG & LLM settings (optional external provider; local_rag works with zero paid API)
    HOSPIBOT_LLM_PROVIDER = os.getenv("HOSPIBOT_LLM_PROVIDER", "local_rag").strip().lower()
    HOSPIBOT_API_KEY = os.getenv("HOSPIBOT_API_KEY", "").strip()
    HOSPIBOT_API_BASE_URL = os.getenv("HOSPIBOT_API_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    HOSPIBOT_MODEL = os.getenv("HOSPIBOT_MODEL", "gpt-4o-mini").strip()
    HOSPIBOT_EMBEDDING_MODEL = os.getenv("HOSPIBOT_EMBEDDING_MODEL", "").strip()
    HOSPIBOT_TIMEOUT_SECONDS = int(os.getenv("HOSPIBOT_TIMEOUT_SECONDS", "20"))
    HOSPIBOT_RETENTION_DAYS = max(1, int(os.getenv("HOSPIBOT_RETENTION_DAYS", "90")))
    HOSPIBOT_RATE_LIMIT_MAX = int(os.getenv("HOSPIBOT_RATE_LIMIT_MAX", "20"))
    HOSPIBOT_RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("HOSPIBOT_RATE_LIMIT_WINDOW_SECONDS", "60"))

    @classmethod
    def is_email_configured(cls, app_config=None):
        cfg = app_config or {}
        host = str(cfg.get("SMTP_HOST", cls.SMTP_HOST) or "").strip()
        sender = str(cfg.get("SMTP_FROM_EMAIL", cls.SMTP_FROM_EMAIL) or "").strip()
        return bool(host and sender)

    @classmethod
    def is_local_email_preview_enabled(cls, app_config=None):
        """Local email preview is strictly disabled in production and when SMTP is configured."""
        if cls.is_production(app_config):
            return False
        if cls.is_email_configured(app_config):
            return False
        cfg = app_config or {}
        if "LOCAL_EMAIL_PREVIEW" in cfg:
            return bool(cfg["LOCAL_EMAIL_PREVIEW"])
        return bool(cls.LOCAL_EMAIL_PREVIEW)

    @classmethod
    def is_local_otp_enabled(cls, app_config=None):
        """Local demo OTP capture is strictly disabled in production and when SMTP is configured."""
        return cls.is_local_email_preview_enabled(app_config)

    @classmethod
    def get_app_env(cls, app_config=None):
        cfg = app_config or {}
        if "APP_ENV" in cfg and str(cfg["APP_ENV"]).strip():
            return str(cfg["APP_ENV"]).strip().lower()
        if "FLASK_ENV" in cfg and str(cfg["FLASK_ENV"]).strip():
            return str(cfg["FLASK_ENV"]).strip().lower()
        return cls.APP_ENV

    @classmethod
    def is_production(cls, app_config=None):
        return cls.get_app_env(app_config) == "production"

    @classmethod
    def is_demo(cls, app_config=None):
        return cls.get_app_env(app_config) == "demo"

    @classmethod
    def is_simulated_whatsapp(cls, app_config=None):
        """Return True ONLY when simulated dispatch is enabled outside production."""
        if cls.is_production(app_config):
            return False
        cfg = app_config or {}
        if "SIMULATED_WHATSAPP_DISPATCH" in cfg:
            return bool(cfg["SIMULATED_WHATSAPP_DISPATCH"])
        return bool(cls.SIMULATED_WHATSAPP_DISPATCH)

    @classmethod
    def is_whatsapp_configured(cls):
        """Return True when required Meta WhatsApp Cloud API credentials are set."""
        return bool(cls.WHATSAPP_PHONE_NUMBER_ID and cls.WHATSAPP_ACCESS_TOKEN)

    @classmethod
    def validate_runtime_config(cls, app_config=None):
        """Reject insecure or cross-environment configurations clearly on startup."""
        cfg = app_config or {}
        app_env = cls.get_app_env(cfg)
        is_prod = app_env == "production"
        is_demo = app_env == "demo"
        debug = bool(cfg.get("DEBUG", cls.DEBUG))
        secret_key = str(cfg.get("SECRET_KEY", cls.SECRET_KEY) or "").strip()
        jwt_secret = str(cfg.get("JWT_SECRET_KEY", cls.JWT_SECRET_KEY) or "").strip()
        cors_origins = cfg.get("CORS_ORIGINS", cls.CORS_ORIGINS)
        allow_unsigned = bool(cfg.get("ALLOW_UNSIGNED_WEBHOOKS", cls.ALLOW_UNSIGNED_WEBHOOKS))
        simulated_wa = bool(cfg.get("SIMULATED_WHATSAPP_DISPATCH", cls.SIMULATED_WHATSAPP_DISPATCH))
        wa_secret = str(cfg.get("WHATSAPP_APP_SECRET", cls.WHATSAPP_APP_SECRET) or "").strip()
        db_name = str(cfg.get("DB_NAME", cls.DB_NAME) or "").strip().lower()

        if app_env not in {"development", "demo", "testing", "production"}:
            raise RuntimeError(
                f"Invalid APP_ENV='{app_env}'. Allowed values: development, demo, testing, production."
            )

        if "*" in cors_origins:
            raise ValueError("CORS_ORIGINS must not contain wildcard '*' when credentials are enabled.")

        if is_demo and not cfg.get("TESTING"):
            if not (db_name == "hospital_campaign_demo" or db_name.endswith("_demo")):
                raise RuntimeError(
                    f"DEMO safety guard blocked startup: DB_NAME='{db_name}' is not a demo database. "
                    "Use 'hospital_campaign_demo' (or a database name ending with '_demo')."
                )
            if debug:
                logger.warning("Running DEMO mode with FLASK_DEBUG=true; consider setting FLASK_DEBUG=false.")

        if is_prod:
            errors = []
            if debug:
                errors.append("FLASK_DEBUG must be false in production.")
            if simulated_wa:
                errors.append("SIMULATED_WHATSAPP_DISPATCH must be false in production.")
            if bool(cfg.get("LOCAL_EMAIL_PREVIEW", cls.LOCAL_EMAIL_PREVIEW)):
                errors.append("LOCAL_EMAIL_PREVIEW must be false in production.")
            if db_name == "hospital_campaign_demo" or db_name.endswith("_demo") or db_name.endswith("_test"):
                errors.append(
                    f"Production safety guard rejected non-production DB_NAME='{db_name}'."
                )
            if cls._USING_EPHEMERAL_SECRET or secret_key in _WEAK_SECRET_VALUES or len(secret_key) < 32:
                errors.append("SECRET_KEY must be explicitly set to a strong secret (>= 32 chars) in production.")
            if cls._USING_EPHEMERAL_JWT_SECRET or jwt_secret in _WEAK_SECRET_VALUES or len(jwt_secret) < 32:
                errors.append("JWT_SECRET_KEY must be explicitly set to a strong secret (>= 32 chars) in production.")
            if secret_key == jwt_secret:
                errors.append("JWT_SECRET_KEY must be different from SECRET_KEY in production.")
            if cls._USING_EPHEMERAL_ENCRYPTION_KEY:
                errors.append("CREDENTIALS_ENCRYPTION_KEY (Fernet key) must be set in production.")
            if allow_unsigned:
                errors.append("ALLOW_UNSIGNED_WEBHOOKS must be false in production.")
            if cls.is_whatsapp_configured() and not wa_secret:
                errors.append("WHATSAPP_APP_SECRET is required in production when WhatsApp API is configured.")
            if errors:
                raise RuntimeError("Insecure production configuration detected:\n - " + "\n - ".join(errors))
            if any("localhost" in o or "127.0.0.1" in o for o in cors_origins):
                logger.warning("CORS_ORIGINS contains localhost/127.0.0.1 in production mode.")
        else:
            if not cfg.get("TESTING"):
                if cls._USING_EPHEMERAL_SECRET or cls._USING_EPHEMERAL_JWT_SECRET:
                    logger.warning(
                        "SECRET_KEY/JWT_SECRET_KEY not set in %s; using ephemeral process-only keys. "
                        "Tokens will invalidate on restart.",
                        ENV_PATH.name,
                    )
                if simulated_wa:
                    logger.info(
                        "SIMULATED_WHATSAPP_DISPATCH=true: outbound Meta Graph API calls are disabled; "
                        "messages will be recorded strictly as 'simulated'."
                    )
                if not wa_secret and not allow_unsigned:
                    logger.info(
                        "WHATSAPP_APP_SECRET is not set: POST /api/webhooks/whatsapp is fail-closed (returns 403)."
                    )
