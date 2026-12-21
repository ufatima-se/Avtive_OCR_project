"""Staff console: waitlist, chatbot conversations, knowledge base, scanner statistics, audit log."""
from __future__ import annotations

import csv
import io
from datetime import timedelta

from flask import Blueprint, Response, current_app, flash, redirect, render_template, request, session, url_for
from sqlalchemy import func

from ..extensions import db
from ..models import (AuditLog, ChatMessage, ChatSession, KnowledgeEntry, ScannedContact, StaffUser,
                      WaitlistEntry, utcnow)
from ..security import audit, current_staff, staff_required
from ..services.chatbot.engine import FALLBACK_INTENT
from ..services.validation import clean

bp = Blueprint("admin", __name__)
PAGE_SIZE = 20


@bp.context_processor
def inject_staff():
    return {"staff": current_staff()}


def _safe_next(target: str | None) -> str:
    return target if target and target.startswith("/admin") and "//" not in target else url_for("admin.dashboard")


# ------------------------------------------------------------------ authentication

@bp.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        email = clean(request.form.get("email"), 255).lower()
        password = request.form.get("password", "")
        user = StaffUser.query.filter_by(email=email).first()
        now = utcnow()
        if user and user.locked_until and user.locked_until > now:
            error = "Too many failed attempts. This account is locked for 15 minutes."
            audit("login_blocked", email, actor=email)
        elif user and user.is_active and user.check_password(password):
            user.failed_logins, user.locked_until = 0, None
            session.clear()
            session["staff_id"] = user.id
            session.permanent = True
            audit("login", "", actor=email)
            db.session.commit()
            return redirect(_safe_next(request.args.get("next")))
        else:
            error = "Email or password is incorrect."
            if user:
                user.failed_logins += 1
                if user.failed_logins >= current_app.config["LOGIN_MAX_ATTEMPTS"]:
                    user.locked_until = now + timedelta(minutes=current_app.config["LOGIN_LOCK_MINUTES"])
                    user.failed_logins = 0
            audit("login_failed", "", actor=email or "unknown")
        db.session.commit()
    return render_template("admin/login.html", error=error)


@bp.post("/logout")
def logout():
    if current_staff():
        audit("logout")
        db.session.commit()
    session.clear()
    return redirect(url_for("admin.login"))


# ------------------------------------------------------------------ dashboard

@bp.get("/")
@staff_required
def dashboard():
    week_ago = utcnow() - timedelta(days=7)
    bot_msgs = ChatMessage.query.filter_by(sender="bot")
    answered = bot_msgs.filter(ChatMessage.intent.notin_([FALLBACK_INTENT])).count()
    total_bot = bot_msgs.count()
    rated = bot_msgs.filter(ChatMessage.feedback.isnot(None))
    helpful = rated.filter(ChatMessage.feedback > 0).count()
    stats = {
        "waitlist": WaitlistEntry.query.count(),
        "waitlist_week": WaitlistEntry.query.filter(WaitlistEntry.created_at >= week_ago).count(),
        "conversations": ChatSession.query.count(),
        "answer_rate": round(100 * answered / total_bot) if total_bot else None,
        "helpful_rate": round(100 * helpful / rated.count()) if rated.count() else None,
        "unanswered": bot_msgs.filter_by(intent=FALLBACK_INTENT).count(),
        "scans_saved": ScannedContact.query.count(),
        "avg_ocr": db.session.query(func.avg(ScannedContact.ocr_confidence)).scalar(),
        "handoffs": ChatSession.query.filter_by(handed_off=True).count(),
    }
    by_source = dict(db.session.query(WaitlistEntry.source, func.count()).group_by(WaitlistEntry.source).all())
    by_role = db.session.query(WaitlistEntry.role, func.count()).group_by(WaitlistEntry.role).all()
    top_intents = (db.session.query(ChatMessage.intent, func.count().label("n"))
                   .filter(ChatMessage.sender == "bot", ChatMessage.intent.isnot(None))
                   .group_by(ChatMessage.intent).order_by(func.count().desc()).limit(6).all())
    recent = WaitlistEntry.query.order_by(WaitlistEntry.created_at.desc()).limit(5).all()
    return render_template("admin/dashboard.html", stats=stats, by_source=by_source, by_role=by_role,
                           top_intents=top_intents, recent=recent)


# ------------------------------------------------------------------ waitlist

def _waitlist_query():
    q = clean(request.args.get("q"), 100)
    query = WaitlistEntry.query
    if q:
        like = f"%{q}%"
        query = query.filter(db.or_(WaitlistEntry.name.ilike(like), WaitlistEntry.email.ilike(like)))
    role = request.args.get("role")
    if role in WaitlistEntry.ROLES:
        query = query.filter_by(role=role)
    return query.order_by(WaitlistEntry.created_at.desc()), q, role


@bp.get("/waitlist")
@staff_required
def waitlist():
    query, q, role = _waitlist_query()
    page = query.paginate(page=request.args.get("page", 1, type=int), per_page=PAGE_SIZE, error_out=False)
    return render_template("admin/waitlist.html", page=page, q=q, role=role, roles=WaitlistEntry.ROLES)


@bp.get("/waitlist.csv")
@staff_required
def waitlist_csv():
    query, _q, _role = _waitlist_query()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Name", "Email", "Phone", "Role", "Source", "Joined (PKT)"])
    for e in query.all():
        # Neutralise spreadsheet formula injection in user-supplied text.
        row = [e.name, e.email, e.phone or "", e.role, e.source, (e.created_at + timedelta(hours=5)).strftime("%d-%m-%Y %H:%M")]
        writer.writerow(["'" + v if v[:1] in "=+-@" else v for v in row])
    audit("export_waitlist", f"{query.count()} rows")
    db.session.commit()
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=avtive_waitlist.csv"})


# ------------------------------------------------------------------ conversations

@bp.get("/conversations")
@staff_required
def conversations():
    query = ChatSession.query.filter(ChatSession.messages.any()).order_by(ChatSession.last_active.desc())
    page = query.paginate(page=request.args.get("page", 1, type=int), per_page=PAGE_SIZE, error_out=False)
    return render_template("admin/conversations.html", page=page)


@bp.get("/conversations/<session_id>")
@staff_required
def conversation(session_id: str):
    chat = db.get_or_404(ChatSession, session_id)
    return render_template("admin/conversation.html", chat=chat, messages=chat.messages.all())


@bp.get("/unanswered")
@staff_required
def unanswered():
    misses = (ChatMessage.query.filter_by(sender="bot", intent=FALLBACK_INTENT)
              .order_by(ChatMessage.id.desc()).limit(100).all())
    questions = []
    for miss in misses:
        asked = (ChatMessage.query.filter(ChatMessage.session_id == miss.session_id, ChatMessage.sender == "user",
                                          ChatMessage.id < miss.id).order_by(ChatMessage.id.desc()).first())
        if asked:
            questions.append({"text": asked.text, "when": asked.created_at, "session_id": miss.session_id})
    return render_template("admin/unanswered.html", questions=questions,
                           entries=KnowledgeEntry.query.order_by(KnowledgeEntry.title).all())


# ------------------------------------------------------------------ knowledge base

@bp.get("/knowledge")
@staff_required
def knowledge():
    entries = KnowledgeEntry.query.order_by(KnowledgeEntry.is_active.desc(), KnowledgeEntry.title).all()
    return render_template("admin/knowledge.html", entries=entries)


def _entry_from_form(entry: KnowledgeEntry) -> dict[str, str]:
    errors = {}
    entry.title = clean(request.form.get("title"), 150)
    entry.patterns = "\n".join(clean(p, 200) for p in request.form.get("patterns", "").splitlines() if p.strip())
    entry.answer = (request.form.get("answer") or "").strip()[:2000]
    entry.quick_replies = "|".join(clean(q, 60) for q in request.form.get("quick_replies", "").split("|")
                                   if q.strip())[:300]
    action = request.form.get("action", "")
    entry.action = action if action in {"", "open_scanner", "handoff", "start_waitlist"} else ""
    if not entry.title:
        errors["title"] = "Title is required."
    if len(entry.pattern_list) < 2:
        errors["patterns"] = "Add at least two example questions (one per line)."
    if len(entry.answer) < 10:
        errors["answer"] = "Answer must be at least 10 characters."
    return errors


@bp.route("/knowledge/new", methods=["GET", "POST"])
@bp.route("/knowledge/<int:entry_id>", methods=["GET", "POST"])
@staff_required
def knowledge_edit(entry_id: int | None = None):
    entry = db.get_or_404(KnowledgeEntry, entry_id) if entry_id else KnowledgeEntry(is_active=True)
    errors = {}
    if request.method == "POST":
        errors = _entry_from_form(entry)
        if not entry_id:
            base = "".join(ch if ch.isalnum() else "_" for ch in entry.title.lower()).strip("_")[:50] or "custom"
            slug, n = base, 2
            while KnowledgeEntry.query.filter_by(intent=slug).first():
                slug, n = f"{base}_{n}", n + 1
            entry.intent = slug
        if not errors:
            db.session.add(entry)
            audit("kb_update" if entry_id else "kb_create", entry.title)
            db.session.commit()
            flash("Answer saved. The assistant uses it immediately.", "success")
            return redirect(url_for("admin.knowledge"))
    prefill = request.args.get("q", "") if not entry_id and request.method == "GET" else ""
    return render_template("admin/knowledge_edit.html", entry=entry, errors=errors, prefill=prefill)


@bp.post("/knowledge/<int:entry_id>/toggle")
@staff_required
def knowledge_toggle(entry_id: int):
    entry = db.get_or_404(KnowledgeEntry, entry_id)
    entry.is_active = not entry.is_active
    audit("kb_toggle", f"{entry.title} -> {'on' if entry.is_active else 'off'}")
    db.session.commit()
    return redirect(url_for("admin.knowledge"))


# ------------------------------------------------------------------ audit log

@bp.get("/audit")
@staff_required
def audit_log():
    page = AuditLog.query.order_by(AuditLog.id.desc()).paginate(
        page=request.args.get("page", 1, type=int), per_page=30, error_out=False)
    return render_template("admin/audit.html", page=page)
