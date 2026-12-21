"""Avtive Assistant – dialogue manager.

Pipeline for every user message:
1. If a guided flow is active (joining the waitlist), the message fills the
   next slot: validated, re-asked on error, cancellable at any time.
2. Otherwise the intent classifier (TF-IDF, see ``nlp.py``) picks the closest
   knowledge-base entry. Above the confidence threshold its approved answer is
   returned, together with quick replies and UI actions.
3. Below the threshold, the optional LLM provider may answer from the same
   facts; failing that, a fallback suggests the nearest topics and, after
   repeated misses, offers a human hand-off. Misses are logged so staff can
   extend the knowledge base.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from flask import current_app

from ...extensions import db
from ...models import ChatMessage, ChatSession, KnowledgeEntry, WaitlistEntry
from ..validation import clean, validate_email, validate_name
from ..waitlist import join_waitlist, normalise_role
from .knowledge import active_entries
from .llm import LlmProvider
from .nlp import TfidfIndex

CANCEL_WORDS = {"cancel", "stop", "quit", "exit", "never mind", "nevermind", "no thanks", "not now"}
DEFAULT_SUGGESTIONS = ["What is Avtive?", "Scan a business card", "Join the waitlist"]
FALLBACK_INTENT = "fallback"


@dataclass
class BotReply:
    text: str
    intent: str
    confidence: float = 1.0
    quick_replies: list[str] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class KbItem:
    """Immutable snapshot of a knowledge-base entry (safe to cache across requests)."""
    intent: str
    title: str
    answer: str
    quick_reply_list: list[str]
    action: str

    @classmethod
    def from_entry(cls, e: KnowledgeEntry) -> "KbItem":
        return cls(e.intent, e.title, e.answer, e.quick_reply_list, e.action or "")


class _IndexCache:
    """Rebuilds the TF-IDF index only when the knowledge base changes."""

    def __init__(self) -> None:
        self._signature = None
        self.index: TfidfIndex | None = None
        self.entries: dict[str, KbItem] = {}

    def get(self) -> tuple[TfidfIndex, dict[str, KbItem]]:
        entries = active_entries()
        signature = tuple((e.id, e.updated_at) for e in entries)
        if signature != self._signature or self.index is None:
            self.entries = {e.intent: KbItem.from_entry(e) for e in entries}
            self.index = TfidfIndex({e.intent: e.pattern_list + [e.title] for e in entries})
            self._signature = signature
        return self.index, self.entries


_cache = _IndexCache()


def reset_index_cache() -> None:
    global _cache
    _cache = _IndexCache()


class ChatbotService:
    def __init__(self, session: ChatSession):
        self.session = session
        cfg = current_app.config
        self.threshold = cfg["CHAT_MATCH_THRESHOLD"]
        self.llm = LlmProvider(cfg.get("LLM_API_KEY"), cfg["LLM_API_BASE"], cfg["LLM_MODEL"])
        self.contact = {"whatsapp": cfg["CONTACT_WHATSAPP"], "email": cfg["CONTACT_EMAIL"]}

    # ------------------------------------------------------------------ public API

    def welcome(self) -> BotReply:
        return BotReply(
            text="Hi! I'm the Avtive Assistant 👋 Ask me anything about Avtive's digital business card, "
                 "or I can scan a paper business card for you.",
            intent="welcome",
            quick_replies=["What is Avtive?", "Scan a business card", "Join the waitlist", "Talk to a human"],
        )

    def handle(self, raw_text: str) -> BotReply:
        text = clean(raw_text, current_app.config["CHAT_MAX_MESSAGE_LENGTH"])
        self._log("user", text)
        reply = self._respond(text)
        self._log("bot", reply.text, reply.intent, reply.confidence)
        db.session.commit()
        return reply

    # ------------------------------------------------------------------ routing

    def _respond(self, text: str) -> BotReply:
        state = self.session.state
        if state.get("flow") == "waitlist":
            return self._waitlist_step(text, state)

        lowered = text.lower().strip(" .!")
        if lowered == "open the card scanner":
            return BotReply("Opening the Card Scanner…", "open_scanner",
                            actions=[{"type": "link", "label": "Open the card scanner",
                                      "url": "/card-scanner", "auto": True}])

        index, entries = _cache.get()
        ranked = index.rank(text)
        if ranked and ranked[0].score >= self.threshold and ranked[0].key in entries:
            self._set_misses(0)
            return self._answer(entries[ranked[0].key], ranked[0].score)

        generated = self.llm.answer(text, [e.answer for e in entries.values()]) if self.llm.enabled else None
        if generated:
            self._set_misses(0)
            return BotReply(generated, "llm", ranked[0].score if ranked else 0.0,
                            quick_replies=["Talk to a human"])
        return self._fallback(ranked, entries)

    def _answer(self, entry: KbItem, score: float) -> BotReply:
        reply = BotReply(entry.answer, entry.intent, score, quick_replies=entry.quick_reply_list)
        if entry.action == "open_scanner":
            reply.actions.append({"type": "link", "label": "Open the card scanner", "url": "/card-scanner"})
        elif entry.action == "handoff":
            self.session.handed_off = True
            reply.actions += [
                {"type": "link", "label": "Chat on WhatsApp", "url": self.contact["whatsapp"], "external": True},
                {"type": "link", "label": "Email the team", "url": f"mailto:{self.contact['email']}"},
            ]
        elif entry.action == "start_waitlist":
            start = self._start_waitlist()
            reply.text = f"{reply.text}\n\n{start.text}"
            reply.quick_replies = start.quick_replies
        return reply

    def _fallback(self, ranked, entries) -> BotReply:
        misses = self.session.state.get("misses", 0) + 1
        self._set_misses(misses)
        suggestions = [entries[m.key].title for m in ranked if m.score > 0.08 and m.key in entries][:3]
        if misses >= 2:
            return BotReply(
                "Sorry, I still don't have an answer for that. The Avtive team can help you directly:",
                FALLBACK_INTENT, ranked[0].score if ranked else 0.0,
                quick_replies=suggestions or DEFAULT_SUGGESTIONS,
                actions=[{"type": "link", "label": "Chat on WhatsApp", "url": self.contact["whatsapp"],
                          "external": True}],
            )
        return BotReply(
            "I'm not sure I understood that. Could you rephrase it, or pick one of these topics?",
            FALLBACK_INTENT, ranked[0].score if ranked else 0.0,
            quick_replies=suggestions or DEFAULT_SUGGESTIONS,
        )

    # ------------------------------------------------------------------ waitlist flow (slot filling)

    def _start_waitlist(self) -> BotReply:
        self.session.state = {"flow": "waitlist", "step": "name", "data": {}}
        return BotReply("First, what's your full name?", "join_waitlist", quick_replies=["Cancel"])

    def _waitlist_step(self, text: str, state: dict) -> BotReply:
        if text.lower().strip(" .!") in CANCEL_WORDS:
            self.session.state = {}
            return BotReply("No problem – I've cancelled that. Anything else I can help with?",
                            "waitlist_cancelled", quick_replies=DEFAULT_SUGGESTIONS)
        step, data = state.get("step"), state.get("data", {})

        if step == "name":
            problem = validate_name(text)
            if problem:
                return BotReply(problem + " What's your full name?", "join_waitlist", quick_replies=["Cancel"])
            data["name"] = text
            self.session.state = {"flow": "waitlist", "step": "email", "data": data}
            first = text.split()[0]
            return BotReply(f"Nice to meet you, {first}! What's your email address?", "join_waitlist",
                            quick_replies=["Cancel"])

        if step == "email":
            email = text.lower()
            problem = validate_email(email)
            if problem:
                return BotReply(problem, "join_waitlist", quick_replies=["Cancel"])
            if WaitlistEntry.query.filter_by(email=email).first():
                self.session.state = {}
                return BotReply("Good news – that email is already on the Avtive waitlist. "
                                "We'll be in touch when beta access opens.", "waitlist_exists",
                                quick_replies=["Scan a business card", "What is Avtive?"])
            data["email"] = email
            self.session.state = {"flow": "waitlist", "step": "role", "data": data}
            return BotReply("Last one: which best describes you?", "join_waitlist",
                            quick_replies=list(WaitlistEntry.ROLES))

        if step == "role":
            if not normalise_role(text):
                return BotReply("Please choose one of the options below.", "join_waitlist",
                                quick_replies=list(WaitlistEntry.ROLES))
            result = join_waitlist(data.get("name", ""), data.get("email", ""), text, source="chatbot")
            self.session.state = {}
            if not result.ok:
                return BotReply("Sorry, something in your details didn't look right: "
                                + " ".join(result.errors.values()), "waitlist_error",
                                quick_replies=["Join the waitlist"])
            return BotReply(
                f"You're on the list, {data['name'].split()[0]}! 🎉 You'll get priority access and exclusive "
                "perks when Avtive's beta opens.", "waitlist_joined",
                quick_replies=["Scan a business card", "Show me the features"],
            )

        self.session.state = {}
        return self._start_waitlist()

    # ------------------------------------------------------------------ helpers

    def _set_misses(self, n: int) -> None:
        state = self.session.state
        state["misses"] = n
        self.session.state = state

    def _log(self, sender: str, text: str, intent: str | None = None, confidence: float | None = None) -> None:
        db.session.add(ChatMessage(session_id=self.session.id, sender=sender, text=text,
                                   intent=intent, confidence=confidence))
