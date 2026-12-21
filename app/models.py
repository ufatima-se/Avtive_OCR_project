"""Persistent domain model (SQLAlchemy ORM).

Works with SQLite in development and MySQL 8 in production (set DATABASE_URL).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class WaitlistEntry(TimestampMixin, db.Model):
    __tablename__ = "waitlist_entries"

    ROLES = (
        "Student",
        "Freelance/Self Employed",
        "Employee",
        "Business Owner / Founder",
        "Other",
    )
    SOURCES = ("website", "chatbot", "beta-page")

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    phone = db.Column(db.String(30))
    role = db.Column(db.String(40), nullable=False)
    source = db.Column(db.String(20), nullable=False, default="website")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "phone": self.phone,
            "role": self.role,
            "source": self.source,
            "created_at": self.created_at.isoformat(),
        }


class ChatSession(TimestampMixin, db.Model):
    __tablename__ = "chat_sessions"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    last_active = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    state_json = db.Column(db.Text, default="{}")  # dialogue state (slot filling)
    handed_off = db.Column(db.Boolean, default=False)

    messages = db.relationship(
        "ChatMessage", backref="session", lazy="dynamic", cascade="all, delete-orphan",
        order_by="ChatMessage.id",
    )

    @property
    def state(self) -> dict:
        try:
            return json.loads(self.state_json or "{}")
        except ValueError:
            return {}

    @state.setter
    def state(self, value: dict) -> None:
        self.state_json = json.dumps(value or {})


class ChatMessage(TimestampMixin, db.Model):
    __tablename__ = "chat_messages"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(36), db.ForeignKey("chat_sessions.id"), nullable=False, index=True)
    sender = db.Column(db.String(4), nullable=False)  # "user" | "bot"
    text = db.Column(db.Text, nullable=False)
    intent = db.Column(db.String(60))
    confidence = db.Column(db.Float)
    feedback = db.Column(db.SmallInteger)  # +1 helpful, -1 not helpful, NULL none


class KnowledgeEntry(db.Model):
    """One chatbot intent: example questions (patterns) and the approved answer.

    Editable by staff from the admin console, so answers change without code.
    """

    __tablename__ = "knowledge_entries"

    id = db.Column(db.Integer, primary_key=True)
    intent = db.Column(db.String(60), unique=True, nullable=False)
    title = db.Column(db.String(150), nullable=False)
    patterns = db.Column(db.Text, nullable=False)  # one example question per line
    answer = db.Column(db.Text, nullable=False)
    quick_replies = db.Column(db.String(300), default="")  # "|"-separated
    action = db.Column(db.String(40), default="")  # optional UI action id
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    @property
    def pattern_list(self) -> list[str]:
        return [p.strip() for p in (self.patterns or "").splitlines() if p.strip()]

    @property
    def quick_reply_list(self) -> list[str]:
        return [q.strip() for q in (self.quick_replies or "").split("|") if q.strip()]


class ScannedContact(TimestampMixin, db.Model):
    """A contact created from a scanned paper business card.

    Contacts belong to an anonymous owner token (cookie) in this prototype, so a
    visitor only ever sees the cards they scanned themselves. Card images are
    never stored: they are processed in memory and discarded.
    """

    __tablename__ = "scanned_contacts"

    id = db.Column(db.Integer, primary_key=True)
    owner_token = db.Column(db.String(36), nullable=False, index=True)
    full_name = db.Column(db.String(120))
    job_title = db.Column(db.String(120))
    company = db.Column(db.String(150))
    email = db.Column(db.String(255))
    phone = db.Column(db.String(40))
    mobile = db.Column(db.String(40))
    website = db.Column(db.String(255))
    address = db.Column(db.String(300))
    linkedin = db.Column(db.String(255))
    notes = db.Column(db.Text)
    ocr_confidence = db.Column(db.Float)

    EDITABLE = (
        "full_name", "job_title", "company", "email", "phone", "mobile",
        "website", "address", "linkedin", "notes",
    )

    def to_dict(self) -> dict:
        data = {f: getattr(self, f) for f in self.EDITABLE}
        data.update(id=self.id, ocr_confidence=self.ocr_confidence, created_at=self.created_at.isoformat())
        return data


class StaffUser(TimestampMixin, db.Model):
    __tablename__ = "staff_users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    failed_logins = db.Column(db.SmallInteger, default=0, nullable=False)
    locked_until = db.Column(db.DateTime)
    is_active = db.Column(db.Boolean, default=True, nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class AuditLog(TimestampMixin, db.Model):
    """Append-only record of security-relevant events."""

    __tablename__ = "audit_log"

    id = db.Column(db.Integer, primary_key=True)
    actor = db.Column(db.String(255))
    event = db.Column(db.String(60), nullable=False)
    detail = db.Column(db.String(500))
    ip = db.Column(db.String(45))
