# Avtive Web Prototype – AI Assistant & Card Scanner

Working prototype for **Avtive** (NSTP, NUST), built for the SE 200 Software Engineering semester project.
It reproduces the avtive.app website in Avtive's own design language and adds the two features Avtive
asked for:

| Feature | What it does |
|---|---|
| **Avtive Assistant (chatbot)** | Answers questions about Avtive from an editable knowledge base, signs visitors up to the waitlist inside the chat, hands off to a human on WhatsApp/email, logs unanswered questions for staff. |
| **Card Scanner (OCR)** | Turns a photo of a paper business card into a structured contact (name, title, company, phones, email, website, LinkedIn, address) with per-field confidence, edit-before-save, "My contacts" and vCard export. |
| **Staff console** | Waitlist (search, CSV export), chat transcripts, unanswered questions, knowledge-base editor, scanner statistics and audit log. |

## Quick start (Windows, macOS or Linux)

1. **Python 3.11+** and **Tesseract OCR 5**
   - Windows: install from the UB Mannheim build (https://github.com/UB-Mannheim/tesseract/wiki). If `tesseract` is not on PATH, set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` in `.env`.
   - macOS: `brew install tesseract` · Ubuntu: `sudo apt install tesseract-ocr`
2. Install and run:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
   pip install -r requirements-dev.txt
   copy .env.example .env          # macOS/Linux: cp .env.example .env
   flask --app run.py create-staff # creates an admin login for /admin
   python run.py                   # open http://127.0.0.1:5000
   ```
3. Run the checks: `pytest` (66 tests) and `flake8`.

Sample cards for the demo are in `samples/` and on the scanner page ("Try a sample").
Regenerate them with `python scripts/make_sample_cards.py`. All people and companies on them are fictional.

## Pages

| URL | Purpose |
|---|---|
| `/` | Landing page (hero, features, how it works, FAQ) + chat widget on every page |
| `/beta-access` | Beta page with waitlist form |
| `/card-scanner` | OCR card scanner |
| `/contacts` | Contacts the visitor saved from scans |
| `/admin` | Staff console (login required) |

## Architecture

Layered Flask application (presentation → API/blueprints → services → data):

```
app/
  __init__.py          application factory, error handlers, CLI
  config.py            12-factor configuration (env vars)
  models.py            SQLAlchemy entities (SQLite dev / MySQL 8 prod)
  security.py          CSRF, rate limiting, security headers, staff auth, audit
  owner.py             anonymous owner token for "My contacts"
  blueprints/          public pages · JSON API · admin console
  services/
    chatbot/           nlp.py (TF-IDF matcher) · engine.py (dialogue manager) · llm.py (optional) · knowledge base
    ocr/               preprocess.py (OpenCV) · engine.py (Tesseract adapter) · parser.py (field extraction) · vcard.py
    waitlist.py        single waitlist use case shared by modal, beta page and chatbot
    validation.py      server-side validation rules
  templates/ static/   Jinja templates, CSS design tokens, vanilla JS (no inline scripts: strict CSP)
tests/                 pytest suite (unit, API, OCR end-to-end, security)
scripts/               sample-card generator
```

Design patterns: application factory, blueprints, service layer, adapter (OCR engine), strategy
(optional LLM provider), facade (`CardScanner`), repository-style knowledge base with cache.

### JSON API

| Method | Path | Body | Result |
|---|---|---|---|
| POST | `/api/waitlist` | `{name, email, phone?, role, source?}` | 201 / 422 with field errors |
| POST | `/api/chat/session` | `{}` | `{session_id, reply}` |
| POST | `/api/chat/message` | `{session_id, message}` | `{reply: {text, intent, confidence, quick_replies, actions}, message_id}` |
| POST | `/api/chat/feedback` | `{session_id, message_id, helpful}` | 200 |
| POST | `/api/ocr/scan` | multipart `image` | `{fields: {name: {value, confidence}}, raw_text, ocr_confidence, card_detected, elapsed_ms}` |
| POST | `/api/contacts` | contact fields | 201 / 422 |
| DELETE | `/api/contacts/<id>` | – | 200 / 404 (only own contacts) |
| GET | `/api/contacts/<id>/vcard` | – | `text/vcard` |
| POST | `/api/vcard` | contact fields | `text/vcard` |

All state-changing requests need the CSRF token (`X-CSRF-Token` header, taken from the page's meta tag).

## Security and privacy

- Card photos are processed in memory and never written to disk; contacts are visible only to the device that saved them.
- Content type checked by decoding the image (not just the extension); 8 MB and 40-megapixel limits.
- CSRF tokens, strict Content-Security-Policy (no inline script), `X-Frame-Options: DENY`, `nosniff`.
- Rate limits on chat, OCR and forms; staff lockout after 5 failed logins for 15 minutes; 30-minute idle timeout.
- Passwords hashed with Werkzeug (scrypt/PBKDF2); audit log of logins, exports and knowledge-base changes.
- CSV export neutralises spreadsheet formula injection.

## Optional: generative answers

Set `LLM_API_KEY` (any OpenAI-compatible API) to let the assistant answer questions that are not in the
knowledge base. The model only receives the approved answers as facts and is instructed not to invent
prices, dates or features. Without a key the assistant runs fully offline at no cost.

## Deployment

`gunicorn -w 3 -b 0.0.0.0:8000 wsgi:app` behind Nginx with HTTPS; set `FLASK_ENV_NAME=production`,
a strong `SECRET_KEY` and `DATABASE_URL=mysql+pymysql://…`. Use Redis for rate limiting if you run more
than one server process.

## Notes

- Avtive's heading font (Lufga) is commercial; the prototype uses **Outfit** (SIL OFL) as the closest free match,
  with Inter for body text, both self-hosted.
- Some chatbot answers (pricing, teams, data practices) are marked for confirmation by Avtive in
  `app/services/chatbot/knowledge_base.json` and can be edited in the staff console.
