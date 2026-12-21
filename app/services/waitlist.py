"""Waitlist use case: validate and register an early-access request.

Used by the website modal, the beta-access page and the chatbot, so the rules
live in one place.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..extensions import db
from ..models import WaitlistEntry
from .validation import clean, validate_email, validate_name, validate_phone


@dataclass
class WaitlistResult:
    ok: bool
    errors: dict[str, str] = field(default_factory=dict)
    already_registered: bool = False
    entry: WaitlistEntry | None = None


def normalise_role(role: str) -> str | None:
    role = clean(role, 40).lower()
    for option in WaitlistEntry.ROLES:
        if role == option.lower():
            return option
    aliases = {
        "student": "Student", "freelancer": "Freelance/Self Employed", "freelance": "Freelance/Self Employed",
        "self employed": "Freelance/Self Employed", "employee": "Employee", "job": "Employee",
        "founder": "Business Owner / Founder", "business owner": "Business Owner / Founder",
        "owner": "Business Owner / Founder", "ceo": "Business Owner / Founder", "other": "Other",
    }
    return aliases.get(role)


def join_waitlist(name: str, email: str, role: str, phone: str = "", source: str = "website") -> WaitlistResult:
    name, email, phone = clean(name, 100), clean(email, 255).lower(), clean(phone, 30)
    errors: dict[str, str] = {}
    for key, problem in (("name", validate_name(name)), ("email", validate_email(email)),
                         ("phone", validate_phone(phone))):
        if problem:
            errors[key] = problem
    role_value = normalise_role(role)
    if not role_value:
        errors["role"] = "Please choose the option that describes you best."
    if source not in WaitlistEntry.SOURCES:
        source = "website"
    if errors:
        return WaitlistResult(ok=False, errors=errors)

    existing = WaitlistEntry.query.filter_by(email=email).first()
    if existing:
        return WaitlistResult(ok=True, already_registered=True, entry=existing)

    entry = WaitlistEntry(name=name, email=email, phone=phone or None, role=role_value, source=source)
    db.session.add(entry)
    db.session.commit()
    return WaitlistResult(ok=True, entry=entry)
