"""JSON API used by the website's JavaScript (waitlist, chatbot, card scanner, contacts)."""
from __future__ import annotations

from flask import Blueprint, Response, abort, current_app, jsonify, make_response, request

from ..extensions import db
from ..models import ChatMessage, ChatSession, ScannedContact
from ..owner import owner_token
from ..security import rate_limited
from ..services.chatbot import ChatbotService
from ..services.ocr import CardScanner, InvalidImageError, OcrUnavailableError, to_vcard
from ..services.validation import clean, validate_email
from ..services.waitlist import join_waitlist

bp = Blueprint("api", __name__)


def _json() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(make_response(jsonify(error="Expected a JSON body."), 400))
    return data


# ------------------------------------------------------------------ waitlist

@bp.post("/waitlist")
@rate_limited("RATE_LIMIT_FORMS")
def waitlist():
    data = _json()
    result = join_waitlist(
        data.get("name", ""), data.get("email", ""), data.get("role", ""),
        data.get("phone", ""), source=data.get("source", "website"),
    )
    if not result.ok:
        return jsonify(ok=False, errors=result.errors), 422
    message = ("You're already on the waitlist – we'll be in touch soon!" if result.already_registered
               else "You're on the list! We'll email you when beta access opens.")
    return jsonify(ok=True, message=message, already_registered=result.already_registered), 201


# ------------------------------------------------------------------ chatbot

@bp.post("/chat/session")
@rate_limited("RATE_LIMIT_CHAT")
def chat_session():
    session = ChatSession()
    db.session.add(session)
    db.session.commit()
    return jsonify(session_id=session.id, reply=ChatbotService(session).welcome().to_dict()), 201


@bp.post("/chat/message")
@rate_limited("RATE_LIMIT_CHAT")
def chat_message():
    data = _json()
    session = db.session.get(ChatSession, str(data.get("session_id", "")))
    if session is None:
        return jsonify(error="Chat session not found. Please start a new chat."), 404
    text = clean(data.get("message", ""), current_app.config["CHAT_MAX_MESSAGE_LENGTH"])
    if not text:
        return jsonify(error="Please type a message."), 400
    reply = ChatbotService(session).handle(text)
    last_bot = (ChatMessage.query.filter_by(session_id=session.id, sender="bot")
                .order_by(ChatMessage.id.desc()).first())
    return jsonify(reply=reply.to_dict(), message_id=last_bot.id)


@bp.post("/chat/feedback")
@rate_limited("RATE_LIMIT_CHAT")
def chat_feedback():
    data = _json()
    msg = db.session.get(ChatMessage, int(data.get("message_id") or 0))
    if msg is None or msg.sender != "bot" or msg.session_id != data.get("session_id"):
        return jsonify(error="Message not found."), 404
    msg.feedback = 1 if data.get("helpful") else -1
    db.session.commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ card scanner (OCR)

@bp.post("/ocr/scan")
@rate_limited("RATE_LIMIT_OCR")
def ocr_scan():
    upload = request.files.get("image")
    if upload is None or not upload.filename:
        return jsonify(error="Please choose a photo of a business card."), 400
    ext = upload.filename.rsplit(".", 1)[-1].lower() if "." in upload.filename else ""
    if ext not in current_app.config["OCR_ALLOWED_EXTENSIONS"]:
        return jsonify(error="Please upload a JPG, PNG or WEBP photo."), 415
    try:
        outcome = CardScanner().scan(upload.read())  # processed in memory, never written to disk
    except InvalidImageError as exc:
        return jsonify(error=str(exc)), 422
    except OcrUnavailableError as exc:
        current_app.logger.error("OCR unavailable: %s", exc)
        return jsonify(error="The card scanner is temporarily unavailable. Please try again later."), 503
    payload = outcome.to_dict()
    if not any(f["value"] for f in payload["fields"].values()):
        payload["warning"] = ("We couldn't find any contact details. Try a sharper photo with the card "
                              "filling most of the frame.")
    return jsonify(payload)


def _contact_fields(data: dict) -> tuple[dict, dict]:
    limits = {"notes": 1000, "address": 300}
    fields = {k: clean(data.get(k), limits.get(k, 255)) or None for k in ScannedContact.EDITABLE}
    errors = {}
    if not (fields["full_name"] or fields["company"] or fields["email"]):
        errors["full_name"] = "Add at least a name, company or email."
    if fields["email"] and validate_email(fields["email"]):
        errors["email"] = validate_email(fields["email"])
    return fields, errors


@bp.post("/contacts")
@rate_limited("RATE_LIMIT_FORMS")
def save_contact():
    data = _json()
    fields, errors = _contact_fields(data)
    if errors:
        return jsonify(ok=False, errors=errors), 422
    confidence = data.get("ocr_confidence")
    contact = ScannedContact(owner_token=owner_token(), **fields,
                             ocr_confidence=float(confidence) if isinstance(confidence, (int, float)) else None)
    db.session.add(contact)
    db.session.commit()
    return jsonify(ok=True, contact=contact.to_dict()), 201


def _owned_contact(contact_id: int) -> ScannedContact:
    contact = db.session.get(ScannedContact, contact_id)
    if contact is None or contact.owner_token != owner_token():
        abort(404)  # same answer for "missing" and "not yours": no information leak
    return contact


@bp.delete("/contacts/<int:contact_id>")
def delete_contact(contact_id: int):
    db.session.delete(_owned_contact(contact_id))
    db.session.commit()
    return jsonify(ok=True)


def _vcard_response(fields: dict) -> Response:
    slug = "".join(ch for ch in (fields.get("full_name") or "contact") if ch.isalnum() or ch == " ").strip()
    filename = (slug.replace(" ", "_") or "contact") + ".vcf"
    return Response(to_vcard(fields), mimetype="text/vcard",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@bp.get("/contacts/<int:contact_id>/vcard")
def contact_vcard(contact_id: int):
    return _vcard_response(_owned_contact(contact_id).to_dict())


@bp.post("/vcard")
def vcard_from_fields():
    fields, errors = _contact_fields(_json())
    if errors:
        return jsonify(ok=False, errors=errors), 422
    return _vcard_response(fields)
