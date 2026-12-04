"""Application configuration for SmartAttend AI (local and cloud deployments)."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from cryptography.fernet import Fernet
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _load_or_generate_key(env_name: str, key_file: Path) -> bytes:
    """Load an encryption key from env or persist a generated local dev key."""
    raw = os.getenv(env_name, "").strip()
    if raw:
        return raw.encode("utf-8")
    if key_file.exists():
        return key_file.read_bytes().strip()
    key_file.parent.mkdir(parents=True, exist_ok=True)
    generated = Fernet.generate_key()
    key_file.write_bytes(generated)
    return generated


def parse_mysql_url(raw_url: str) -> dict[str, str | int]:
    """Parse mysql:// or mysql+pymysql:// connection URLs from cloud providers."""
    parsed = urlparse(raw_url)
    return {
        "host": parsed.hostname or "127.0.0.1",
        "port": int(parsed.port or 3306),
        "user": unquote(parsed.username or "root"),
        "password": unquote(parsed.password or ""),
        "database": (parsed.path or "/smartattend_ai").lstrip("/") or "smartattend_ai",
    }


def _resolve_mysql_config() -> dict[str, str | int]:
    db_url = (os.getenv("MYSQL_URL") or os.getenv("DATABASE_URL") or "").strip()
    if db_url.startswith("mysql"):
        return parse_mysql_url(db_url)
    return {
        "host": os.getenv("MYSQL_HOST") or os.getenv("MYSQLHOST") or "127.0.0.1",
        "port": int(os.getenv("MYSQL_PORT") or os.getenv("MYSQLPORT") or "3306"),
        "user": os.getenv("MYSQL_USER") or os.getenv("MYSQLUSER") or "root",
        "password": os.getenv("MYSQL_PASSWORD") or os.getenv("MYSQLPASSWORD") or "",
        "database": os.getenv("MYSQL_DATABASE") or os.getenv("MYSQLDATABASE") or "smartattend_ai",
    }


_MYSQL = _resolve_mysql_config()


class Config:
    """Base Flask, database, and ML configuration."""

    BASE_DIR = BASE_DIR
    SECRET_KEY = os.getenv("SECRET_KEY") or _load_or_generate_key(
        "FLASK_APP_SECRET_FILE", BASE_DIR / "instance" / "flask_secret.key"
    ).decode("utf-8")
    BIOMETRIC_ENCRYPTION_KEY = _load_or_generate_key(
        "BIOMETRIC_ENCRYPTION_KEY", BASE_DIR / "instance" / "biometric.key"
    )

    # Server & proxy settings
    APP_HOST = os.getenv("APP_HOST", "127.0.0.1")
    APP_PORT = int(os.getenv("PORT") or os.getenv("APP_PORT") or "5000")
    FLASK_DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    AUTO_INIT_DB = os.getenv("AUTO_INIT_DB", "false").lower() == "true"
    SEED_DEMO_DATA = os.getenv("SEED_DEMO_DATA", "false").lower() == "true"

    # Session & CSRF security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
    WTF_CSRF_TIME_LIMIT = 28800
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # 8 MB max upload/frame payload

    # File storage (profile avatars only; raw enrollment face samples are NOT stored)
    UPLOAD_PROFILE_DIR = BASE_DIR / "static" / "uploads" / "profiles"
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

    # MySQL configuration
    MYSQL_HOST = str(_MYSQL["host"])
    MYSQL_PORT = int(_MYSQL["port"])
    MYSQL_USER = str(_MYSQL["user"])
    MYSQL_PASSWORD = str(_MYSQL["password"])
    MYSQL_DATABASE = str(_MYSQL["database"])
    MYSQL_SSL_REQUIRED = os.getenv("MYSQL_SSL_REQUIRED", "false").lower() == "true"
    MYSQL_SSL_CA = os.getenv("MYSQL_SSL_CA", "").strip()

    # Machine learning & recognition parameters
    INSIGHTFACE_ROOT = Path(os.getenv("INSIGHTFACE_ROOT") or (BASE_DIR / "models" / "insightface"))
    INSIGHTFACE_MODEL_NAME = os.getenv("INSIGHTFACE_MODEL_NAME", "buffalo_l")
    FACE_SIMILARITY_THRESHOLD = float(os.getenv("FACE_SIMILARITY_THRESHOLD", "0.45"))
    DUPLICATE_ENROLLMENT_THRESHOLD = float(os.getenv("DUPLICATE_ENROLLMENT_THRESHOLD", "0.58"))
    LIVENESS_MIN_SCORE = float(os.getenv("LIVENESS_MIN_SCORE", "0.55"))
    MIN_FACE_SIZE_PX = int(os.getenv("MIN_FACE_SIZE_PX", "70"))
    MIN_BLUR_LAPLACIAN = float(os.getenv("MIN_BLUR_LAPLACIAN", "45.0"))
    ENROLLMENT_SAMPLES_REQUIRED = int(os.getenv("ENROLLMENT_SAMPLES_REQUIRED", "5"))
    ATTENDANCE_LOW_THRESHOLD_PCT = float(os.getenv("ATTENDANCE_LOW_THRESHOLD_PCT", "75.0"))
