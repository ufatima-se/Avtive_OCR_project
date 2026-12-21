"""Application configuration.

Values are read from environment variables (see ``.env.example``) so that the
same code runs in development, testing and production without changes
(12-factor app). Defaults are safe for local development only.
"""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

try:  # load .env for local development (optional dependency)
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:  # pragma: no cover
    pass


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'instance' / 'avtive.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Sessions
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=30)  # staff idle timeout
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", False)

    # Uploads (OCR)
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # 8 MB hard limit per request
    OCR_ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
    OCR_MAX_PIXELS = 40_000_000
    TESSERACT_CMD = os.environ.get("TESSERACT_CMD")  # e.g. C:\Program Files\Tesseract-OCR\tesseract.exe
    OCR_LANG = os.environ.get("OCR_LANG", "eng")

    # Chatbot
    CHAT_MATCH_THRESHOLD = float(os.environ.get("CHAT_MATCH_THRESHOLD", "0.30"))
    CHAT_MAX_MESSAGE_LENGTH = 500
    LLM_API_KEY = os.environ.get("LLM_API_KEY")  # optional, OpenAI-compatible endpoint
    LLM_API_BASE = os.environ.get("LLM_API_BASE", "https://api.openai.com/v1")
    LLM_MODEL = os.environ.get("LLM_MODEL", "gpt-4o-mini")

    # Abuse protection (requests per minute per client IP)
    RATE_LIMIT_CHAT = int(os.environ.get("RATE_LIMIT_CHAT", "30"))
    RATE_LIMIT_OCR = int(os.environ.get("RATE_LIMIT_OCR", "10"))
    RATE_LIMIT_FORMS = int(os.environ.get("RATE_LIMIT_FORMS", "10"))

    # Staff login lockout
    LOGIN_MAX_ATTEMPTS = 5
    LOGIN_LOCK_MINUTES = 15

    CONTACT_PHONE = "+92 312 5175041"
    CONTACT_WHATSAPP = "https://wa.me/923125175041"
    CONTACT_EMAIL = "info@avtive.app"


class DevelopmentConfig(Config):
    DEBUG = True


class TestingConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    RATE_LIMIT_CHAT = 1000
    RATE_LIMIT_OCR = 1000
    RATE_LIMIT_FORMS = 1000


class ProductionConfig(Config):
    SESSION_COOKIE_SECURE = True


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
