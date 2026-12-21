"""Cross-cutting security services: CSRF, rate limiting, headers, staff auth, audit."""
from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from functools import wraps

from flask import abort, current_app, g, jsonify, make_response, redirect, request, session, url_for

from .extensions import db
from .models import AuditLog, StaffUser

# ---------------------------------------------------------------- CSRF

CSRF_SESSION_KEY = "_csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def csrf_token() -> str:
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def verify_csrf() -> None:
    """Reject state-changing requests without a valid token (form field or header)."""
    if request.method in SAFE_METHODS or current_app.config.get("TESTING"):
        return
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    expected = session.get(CSRF_SESSION_KEY, "")
    if not expected or not hmac.compare_digest(sent, expected):
        if request.path.startswith("/api/"):
            abort(make_response(jsonify(error="Your session expired. Please refresh the page and try again."), 400))
        abort(400)


# ---------------------------------------------------------------- Rate limiting

class RateLimiter:
    """Sliding-window limiter kept in memory (one process). Use Redis in production."""

    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def rate_limited(config_key: str):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            key = f"{view.__name__}:{request.remote_addr}"
            if not limiter.allow(key, current_app.config[config_key]):
                return jsonify(error="Too many requests. Please wait a minute and try again."), 429
            return view(*args, **kwargs)
        return wrapper
    return decorator


# ---------------------------------------------------------------- Security headers

def apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; "
        "script-src 'self'; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'",
    )
    return response


# ---------------------------------------------------------------- Staff authentication

def current_staff() -> StaffUser | None:
    if "staff" in g:
        return g.staff
    uid = session.get("staff_id")
    g.staff = db.session.get(StaffUser, uid) if uid else None
    if g.staff is not None and not g.staff.is_active:
        g.staff = None
    return g.staff


def staff_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_staff() is None:
            return redirect(url_for("admin.login", next=request.path))
        session.permanent = True  # refresh the 30-minute idle timeout
        return view(*args, **kwargs)
    return wrapper


def audit(event: str, detail: str = "", actor: str | None = None) -> None:
    staff = current_staff()
    db.session.add(AuditLog(
        actor=actor or (staff.email if staff else "anonymous"),
        event=event,
        detail=detail[:500],
        ip=request.remote_addr,
    ))
