"""vCard 3.0 export (RFC 2426) so a scanned contact can be saved to any phone."""
from __future__ import annotations


def _esc(value: str | None) -> str:
    return (value or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def to_vcard(contact: dict) -> str:
    name = (contact.get("full_name") or "").strip()
    parts = name.split()
    family = parts[-1] if len(parts) > 1 else ""
    given = " ".join(parts[:-1]) if len(parts) > 1 else name
    lines = [
        "BEGIN:VCARD",
        "VERSION:3.0",
        f"N:{_esc(family)};{_esc(given)};;;",
        f"FN:{_esc(name) or 'Unnamed contact'}",
    ]
    optional = (
        ("company", "ORG:{}"), ("job_title", "TITLE:{}"), ("email", "EMAIL;TYPE=INTERNET,WORK:{}"),
        ("mobile", "TEL;TYPE=CELL:{}"), ("phone", "TEL;TYPE=WORK,VOICE:{}"), ("website", "URL:{}"),
        ("linkedin", "X-SOCIALPROFILE;TYPE=linkedin:{}"), ("address", "ADR;TYPE=WORK:;;{};;;;"),
        ("notes", "NOTE:{}"),
    )
    for key, template in optional:
        if contact.get(key):
            lines.append(template.format(_esc(contact[key])))
    lines.append("END:VCARD")
    return "\r\n".join(lines) + "\r\n"
