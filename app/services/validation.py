"""Server-side input validation shared by forms, the chatbot and the API."""
from __future__ import annotations

import re

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-()]{6,18}[0-9]$")
NAME_RE = re.compile(r"^[^\W\d_][^\d<>{}@#$%^*=+|\\/~`]{1,99}$", re.UNICODE)


def clean(text: str | None, max_len: int = 255) -> str:
    """Trim, collapse whitespace and cap length."""
    return re.sub(r"\s+", " ", (text or "")).strip()[:max_len]


def validate_email(value: str) -> str | None:
    if not value:
        return "Email address is required."
    if not EMAIL_RE.match(value) or len(value) > 255:
        return "Please enter a valid email address, e.g. name@company.com."
    return None


def validate_name(value: str) -> str | None:
    if not value:
        return "Name is required."
    if len(value) < 2 or not NAME_RE.match(value):
        return "Please enter your name using letters only."
    return None


def validate_phone(value: str, required: bool = False) -> str | None:
    if not value:
        return "Phone number is required." if required else None
    if not PHONE_RE.match(value):
        return "Please enter a valid phone number, e.g. +92 312 1234567."
    return None


def validate_password(value: str) -> str | None:
    if len(value or "") < 8 or not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value) \
            or not re.search(r"[^A-Za-z0-9]", value):
        return "Password must be at least 8 characters with a letter, a digit and a special character."
    return None
