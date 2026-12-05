"""Application configuration loaded from environment variables (local + Vercel serverless)."""

import os
from pathlib import Path
import tempfile
from urllib.parse import parse_qs, unquote, urlparse


BASE_DIR = Path(__file__).resolve().parent
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))


def _load_dotenv_file(env_path: Path) -> None:
    """Load key=value pairs from .env without requiring python-dotenv at import time."""
    if IS_VERCEL or not env_path.exists():
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(env_path)
        return
    except ImportError:
        pass

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv_file(BASE_DIR / ".env")


def _parse_mysql_url() -> dict[str, str]:
    raw_url = (os.environ.get("MYSQL_URL") or os.environ.get("DATABASE_URL") or "").strip()
    if not raw_url.startswith(("mysql://", "mysql+pymysql://", "mysql+mysqlconnector://")):
        return {}
    parsed = urlparse(raw_url)
    qs = parse_qs(parsed.query)
    ssl_flag = ""
    if "ssl" in qs or "ssl-mode" in qs or "sslmode" in qs:
        ssl_val = (qs.get("ssl") or qs.get("ssl-mode") or qs.get("sslmode") or [""])[0].lower()
        ssl_flag = "false" if ssl_val in ("false", "0", "disable", "disabled") else "true"
    return {
        "host": parsed.hostname or "",
        "port": str(parsed.port or 3306),
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "database": parsed.path.lstrip("/"),
        "ssl": ssl_flag,
    }


_MYSQL_URL_CFG = _parse_mysql_url()
_HAS_EXPLICIT_MYSQL = bool(os.environ.get("MYSQL_HOST") or _MYSQL_URL_CFG.get("host"))
_DEFAULT_RUNTIME_DIR = str(Path(tempfile.gettempdir()) / "nammaops") if IS_VERCEL else str(BASE_DIR)


class Config:
    BASE_DIR = BASE_DIR
    IS_VERCEL = IS_VERCEL
    RUNTIME_DIR = Path(os.environ.get("OPS_RUNTIME_DIR", _DEFAULT_RUNTIME_DIR))
    GENERATED_DIR = RUNTIME_DIR / "generated_files"
    UPLOAD_DIR = GENERATED_DIR / "uploads"
    REPORT_DIR = GENERATED_DIR / "reports"
    INVOICE_DIR = GENERATED_DIR / "invoices"
    LOG_DIR = RUNTIME_DIR / "logs"

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-operations-copilot-change-in-prod")
    PORT = int(os.environ.get("PORT", "5000"))
    DEBUG = False if IS_VERCEL else os.environ.get("FLASK_DEBUG", "True").lower() in ("1", "true", "yes")

    # Database configuration (MySQL primary; automatic writable /tmp SQLite fallback on zero-config Vercel previews)
    DB_MODE = os.environ.get(
        "DB_MODE",
        "sqlite_test" if (IS_VERCEL and not _HAS_EXPLICIT_MYSQL) else "mysql",
    ).lower()
    MYSQL_HOST = os.environ.get("MYSQL_HOST") or _MYSQL_URL_CFG.get("host") or "127.0.0.1"
    MYSQL_PORT = int(os.environ.get("MYSQL_PORT") or _MYSQL_URL_CFG.get("port") or "3306")
    MYSQL_USER = os.environ.get("MYSQL_USER") or _MYSQL_URL_CFG.get("user") or "root"
    MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD") if "MYSQL_PASSWORD" in os.environ else _MYSQL_URL_CFG.get("password", "")
    MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE") or _MYSQL_URL_CFG.get("database") or "operations_copilot"
    MYSQL_SSL = (os.environ.get("MYSQL_SSL") or _MYSQL_URL_CFG.get("ssl") or ("true" if (IS_VERCEL and _HAS_EXPLICIT_MYSQL) else "false")).lower() in ("1", "true", "yes")
    MYSQL_SSL_CA = os.environ.get("MYSQL_SSL_CA", "").strip()
    SQLITE_TEST_PATH = os.environ.get("SQLITE_TEST_PATH", str(RUNTIME_DIR / "logs" / "test_copilot.db"))

    # Security & Admin verification
    ADMIN_INVITE_CODE = os.environ.get("ADMIN_INVITE_CODE", "OPSCOPILOT-ADMIN-2026")
    OTP_EXPIRY_MINUTES = int(os.environ.get("OTP_EXPIRY_MINUTES", "10"))
    DEFAULT_GST_RATE = float(os.environ.get("DEFAULT_GST_RATE", "18.0"))

    # External AI & Integrations
    LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "gemini").lower()
    LLM_API_KEY = os.environ.get("LLM_API_KEY", "").strip()
    LLM_MODEL = os.environ.get("LLM_MODEL", "gemini-2.5-flash").strip()
    OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()

    GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()

    SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USER = os.environ.get("SMTP_USER", "").strip()
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip()
    SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL", "noreply@operationscopilot.local").strip()
    SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "True").lower() in ("1", "true", "yes")

    PAYMENT_GATEWAY = os.environ.get("PAYMENT_GATEWAY", "razorpay_sandbox").strip()
    RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "").strip()
    RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()

    @classmethod
    def ensure_directories(cls) -> None:
        for path in (cls.GENERATED_DIR, cls.UPLOAD_DIR, cls.REPORT_DIR, cls.INVOICE_DIR, cls.LOG_DIR):
            path.mkdir(parents=True, exist_ok=True)

    @classmethod
    def refresh_smtp_from_env(cls) -> None:
        """Reload SMTP_* settings from .env at runtime so edits to .env apply without restart."""
        if cls.DB_MODE == "sqlite_test":
            return
        env_path = cls.BASE_DIR / ".env"
        if not env_path.exists():
            return
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key == "SMTP_HOST":
                cls.SMTP_HOST = value
            elif key == "SMTP_PORT" and value.isdigit():
                cls.SMTP_PORT = int(value)
            elif key == "SMTP_USER":
                cls.SMTP_USER = value
            elif key == "SMTP_PASSWORD":
                cls.SMTP_PASSWORD = value
            elif key == "SMTP_FROM_EMAIL":
                cls.SMTP_FROM_EMAIL = value
            elif key == "SMTP_USE_TLS":
                cls.SMTP_USE_TLS = value.lower() in ("1", "true", "yes")
