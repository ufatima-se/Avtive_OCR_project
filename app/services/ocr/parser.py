"""Turn OCR text lines into structured contact fields.

Pattern-based fields (email, website, LinkedIn, phone numbers) are found with
regular expressions after correcting common OCR confusions. Free-text fields
(name, job title, company, address) are chosen by scoring each remaining line
with keyword lists, text size, position and cross-checks against the email
address and web domain. Every field carries a confidence (0-1) so the user
interface can ask the user to double-check weak guesses.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .engine import OcrLine

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,10}")
LINKEDIN_RE = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/(?:in|company)/[A-Za-z0-9_-]+/?", re.I)
WEB_RE = re.compile(
    r"\b(?:https?://)?(?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*"
    r"\.(?:com|pk|org|net|io|app|co|edu|gov|ai|dev|tech|info|biz|me|uk|ae)(?:\.pk)?\b(?:/[^\s,;]*)?",
    re.I,
)
PHONE_RE = re.compile(r"(?:\+|00)?\(?\d[\d\s\-().]{7,18}\d")

MOBILE_LABELS = ("cell", "mob", "mobile", "whatsapp", "m:", "m.", "c:")
PHONE_LABELS = ("tel", "ph", "phone", "office", "off", "landline", "uan", "t:", "p:", "o:", "direct")
FAX_LABELS = ("fax", "f:")
LABEL_RE = re.compile(
    r"^\s*(?:tel|telephone|ph|phone|office|off|landline|uan|cell|mob|mobile|whatsapp|fax|email|e-mail|"
    r"web|website|url|address|add|e|w|m|t|p|o|c|f|a)\s*[:.\-]\s*", re.I,
)

TITLE_WORDS = {
    "ceo", "cto", "cfo", "coo", "cmo", "founder", "co-founder", "cofounder", "president", "director",
    "manager", "head", "lead", "engineer", "developer", "designer", "officer", "executive", "consultant",
    "analyst", "architect", "specialist", "coordinator", "associate", "assistant", "intern", "student",
    "professor", "lecturer", "partner", "owner", "chairman", "advisor", "administrator", "representative",
    "agent", "accountant", "scientist", "researcher", "supervisor", "strategist", "marketing", "sales",
    "product", "senior", "junior", "principal", "chief", "vp", "vice", "doctor", "dr", "advocate",
}
COMPANY_WORDS = {
    "ltd", "limited", "pvt", "private", "inc", "llc", "llp", "corp", "corporation", "company", "co",
    "technologies", "technology", "tech", "solutions", "systems", "group", "industries", "enterprises",
    "studio", "studios", "labs", "lab", "consulting", "consultants", "agency", "bank", "university",
    "institute", "foods", "traders", "international", "global", "services", "software", "digital",
    "media", "ventures", "holdings", "associates", "partners", "foundation", "school", "college",
    "hospital", "clinic", "marketing", "pharma", "textiles", "motors", "builders", "developers",
}
ADDRESS_WORDS = {
    "street", "st", "road", "rd", "avenue", "ave", "sector", "block", "plot", "floor", "plaza", "tower",
    "building", "suite", "office", "house", "phase", "town", "colony", "lane", "near", "opposite",
    "markaz", "area", "blue", "society", "park", "mall", "centre", "center", "nstp", "nust", "dha",
    "gulberg", "islamabad", "rawalpindi", "lahore", "karachi", "peshawar", "quetta", "multan",
    "faisalabad", "pakistan", "usa", "uae", "dubai", "london", "h-12", "f-7", "g-11", "i-8", "e-11",
}
FREE_MAIL = {"gmail", "yahoo", "hotmail", "outlook", "live", "icloud", "proton", "protonmail", "aol", "ymail"}


@dataclass
class Field:
    value: str = ""
    confidence: float = 0.0


@dataclass
class ParsedCard:
    fields: dict[str, Field] = field(default_factory=dict)
    raw_text: str = ""

    def to_dict(self) -> dict:
        return {
            "fields": {k: {"value": f.value, "confidence": round(f.confidence, 2)} for k, f in self.fields.items()},
            "raw_text": self.raw_text,
        }


# ----------------------------------------------------------------- helpers

def _clean_line(text: str) -> str:
    text = text.replace("©", "@").replace("®", "@").replace("|", " ").replace("_", " ")
    text = re.sub(r"\s*@\s*", "@", text)
    text = re.sub(r"(?<=\w)\s*\.\s*(?=(?:com|pk|org|net|io|app|co|edu)\b)", ".", text, flags=re.I)
    text = re.sub(r"[“”\"'`~^*<>{}\[\]]", "", text)
    return re.sub(r"\s+", " ", text).strip(" -–—•·:;,")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z][a-z\-]*", text.lower())


def _fix_digits(s: str) -> str:
    """Correct letters that OCR often confuses with digits inside phone numbers."""
    table = str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1", "S": "5", "B": "8"})
    return re.sub(r"(?<=[\d\s\-])[OoDlI|SB](?=[\d\s\-])", lambda m: m.group().translate(table), s)


def normalise_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw)
    if raw.strip().startswith("00"):
        digits = digits[2:]
        raw = "+" + raw.strip()[2:]
    if not 10 <= len(digits) <= 13:
        return None
    if raw.strip().startswith("+") or (digits.startswith("92") and len(digits) == 12):
        rest = digits[2:]
        if digits.startswith("92") and rest.startswith("3") and len(digits) == 12:  # PK mobile +92 3xx xxxxxxx
            return f"+92 {rest[:3]} {rest[3:]}"
        if digits.startswith("92") and len(digits) in (11, 12):  # PK landline +92 51 xxxxxxx
            return f"+92 {rest[:2]} {rest[2:]}"
        return "+" + digits
    if digits.startswith("03") and len(digits) == 11:
        return f"+92 {digits[1:4]} {digits[4:]}"
    if digits.startswith("0") and len(digits) in (10, 11):  # PK landline with area code
        return f"+92 {digits[1:3]} {digits[3:]}"
    return digits


def _is_pk_mobile(phone: str) -> bool:
    return phone.startswith("+92 3")


# ----------------------------------------------------------------- main entry point

def parse_card(lines: list[OcrLine]) -> ParsedCard:
    rows = []
    for ln in lines:
        text = _clean_line(ln.text)
        if len(re.sub(r"[^A-Za-z0-9]", "", text)) >= 2:
            rows.append({"text": text, "conf": max(min(ln.confidence / 100, 1.0), 0.0),
                         "height": ln.height, "used": False})
    result = ParsedCard(raw_text="\n".join(r["text"] for r in rows))
    f = result.fields
    for key in ("full_name", "job_title", "company", "email", "phone", "mobile", "website", "address", "linkedin"):
        f[key] = Field()

    _extract_patterns(rows, f)
    _extract_free_text(rows, f)
    return result


def _extract_patterns(rows: list[dict], f: dict[str, Field]) -> None:
    for row in rows:
        text, conf = row["text"], row["conf"]
        lower = text.lower()

        m = EMAIL_RE.search(text.replace(" ", ""))
        if m and not f["email"].value:
            f["email"] = Field(m.group().lower().strip("."), 0.6 + 0.4 * conf)
            row["used"] = True

        m = LINKEDIN_RE.search(text.replace(" ", ""))
        if m and not f["linkedin"].value:
            url = m.group()
            f["linkedin"] = Field(url if url.startswith("http") else f"https://{url}", 0.6 + 0.4 * conf)
            row["used"] = True
            continue

        if not EMAIL_RE.search(text.replace(" ", "")):
            m = WEB_RE.search(text.replace(" ", "") if "www" in lower or "http" in lower else text)
            if m and not f["website"].value and "@" not in m.group():
                site = m.group().rstrip("/.").lower()
                f["website"] = Field(site, 0.55 + 0.4 * conf)
                row["used"] = True

        if any(lower.startswith(label) or f" {label}" in lower for label in FAX_LABELS) and not \
                any(label in lower for label in MOBILE_LABELS + PHONE_LABELS[:4]):
            if PHONE_RE.search(_fix_digits(text)):
                row["used"] = True
            continue
        for segment in re.split(r"[,/|]|\s{3,}|(?i:\b(?=(?:tel|cell|mob|ph|off|fax)))", _fix_digits(text)):
            for m in PHONE_RE.finditer(segment):
                phone = normalise_phone(m.group())
                if not phone:
                    continue
                seg_lower = segment.lower()
                if any(lbl in seg_lower for lbl in FAX_LABELS) and "tel" not in seg_lower:
                    continue
                labelled_mobile = any(lbl in seg_lower for lbl in MOBILE_LABELS)
                labelled_phone = any(re.search(rf"\b{re.escape(lbl)}", seg_lower) for lbl in PHONE_LABELS)
                key = "mobile" if labelled_mobile or (not labelled_phone and _is_pk_mobile(phone)) else "phone"
                if not f[key].value:
                    f[key] = Field(phone, 0.5 + 0.45 * row["conf"])
                elif key == "phone" and not f["mobile"].value and _is_pk_mobile(phone):
                    f["mobile"] = Field(phone, 0.5 + 0.45 * row["conf"])
                row["used"] = True


def _domain_stem(f: dict[str, Field]) -> str:
    for source in (f["email"].value.split("@")[-1] if f["email"].value else "", f["website"].value):
        host = re.sub(r"^(https?://)?(www\.)?", "", source).split("/")[0]
        stem = host.split(".")[0] if host else ""
        if stem and stem not in FREE_MAIL:
            return stem
    return ""


def _extract_free_text(rows: list[dict], f: dict[str, Field]) -> None:
    free = [r for r in rows if not r["used"] and not re.fullmatch(r"[\W\d]+", r["text"])]
    for r in free:
        r["text"] = LABEL_RE.sub("", r["text"]) if LABEL_RE.match(r["text"]) and len(r["text"]) > 12 else r["text"]
    max_h = max((r["height"] for r in free), default=1.0) or 1.0
    domain = _domain_stem(f)
    local = re.sub(r"[^a-z]", " ", f["email"].value.split("@")[0]) if f["email"].value else ""
    local_parts = {p for p in local.split() if len(p) > 2}

    # Address: keyword lines (possibly two consecutive lines).
    address_rows = []
    for r in free:
        words = set(_words(r["text"]))
        digits = sum(ch.isdigit() for ch in r["text"])
        if words & ADDRESS_WORDS and (digits or len(words & ADDRESS_WORDS) >= 2 or "," in r["text"]):
            address_rows.append(r)
    if address_rows:
        f["address"] = Field(", ".join(r["text"] for r in address_rows[:3]),
                             0.45 + 0.4 * min(r["conf"] for r in address_rows[:3]))
        for r in address_rows[:3]:
            r["used"] = True
    free = [r for r in free if not r["used"]]

    # Job title
    titles = [r for r in free if set(_words(r["text"])) & TITLE_WORDS and not re.search(r"\d", r["text"])
              and len(r["text"]) <= 60]
    title_row = None
    if titles:
        title_row = min(titles, key=lambda r: (len(set(_words(r["text"])) & COMPANY_WORDS), -r["conf"]))
        f["job_title"] = Field(title_row["text"], 0.5 + 0.4 * title_row["conf"])
        title_row["used"] = True

    # Company: suffix keywords or a line matching the web/email domain.
    company_row, company_conf = None, 0.0
    for r in free:
        if r["used"]:
            continue
        squashed = re.sub(r"[^a-z]", "", r["text"].lower())
        score = 0.0
        if set(_words(r["text"])) & COMPANY_WORDS:
            score += 0.6
        if domain and len(domain) >= 4 and (domain in squashed or (squashed and squashed in domain)):
            score += 0.8
        if score and score > company_conf:
            company_row, company_conf = r, score
    if company_row:
        f["company"] = Field(company_row["text"], min(0.45 + 0.25 * company_conf, 0.95) * (0.6 + 0.4 * company_row["conf"]))
        company_row["used"] = True

    # Name: 2-4 capitalised words, prominent, near the title, matching the email.
    best, best_score = None, 0.0
    for r in free:
        if r["used"]:
            continue
        tokens = r["text"].replace(".", ". ").split()
        alpha = [t for t in tokens if re.fullmatch(r"[A-Za-z][A-Za-z.'\-]*", t)]
        if not 2 <= len(tokens) <= 4 or len(alpha) != len(tokens):
            continue
        words = set(_words(r["text"]))
        if words & (COMPANY_WORDS | ADDRESS_WORDS):
            continue
        score = 0.3
        if all(t[0].isupper() for t in alpha):
            score += 0.3
        score += 0.3 * (r["height"] / max_h)
        if local_parts and words & local_parts:
            score += 0.5
        if title_row is not None and abs(rows.index(r) - rows.index(title_row)) == 1:
            score += 0.25
        score += 0.1 * (1 - rows.index(r) / max(len(rows), 1))
        if score > best_score:
            best, best_score = r, score
    if best:
        name = " ".join(w.capitalize() if w.isupper() and len(w) > 2 else w for w in best["text"].split())
        f["full_name"] = Field(name, min(0.35 + 0.35 * best_score, 0.97) * (0.6 + 0.4 * best["conf"]))
        best["used"] = True

    if not f["company"].value and domain:
        guess = domain.replace("-", " ").title()
        f["company"] = Field(guess, 0.35)
