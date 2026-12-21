"""Optional generative fallback (any OpenAI-compatible chat-completions API).

Disabled unless LLM_API_KEY is set. The model is grounded in the approved
knowledge-base answers and told to refuse anything outside Avtive's scope, so
the rule-based answers stay the single source of truth. Any error or timeout
returns ``None`` and the bot falls back to its standard reply.
"""
from __future__ import annotations

import json
import logging
import urllib.request

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are the Avtive Assistant on avtive.app, the website of Avtive, a digital business card app. "
    "Answer ONLY using the facts below. If the answer is not in the facts, say you are not sure and "
    "suggest contacting the team on WhatsApp +92 312 5175041 or info@avtive.app. Keep answers under "
    "80 words, friendly and plain. Never invent prices, dates or features.\n\nFACTS:\n{facts}"
)


class LlmProvider:
    def __init__(self, api_key: str | None, base_url: str, model: str, timeout: float = 8.0):
        self.api_key, self.base_url, self.model, self.timeout = api_key, base_url.rstrip("/"), model, timeout

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def answer(self, question: str, facts: list[str]) -> str | None:
        if not self.enabled:
            return None
        body = {
            "model": self.model,
            "temperature": 0.2,
            "max_tokens": 220,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT.format(facts="\n".join(f"- {f}" for f in facts))},
                {"role": "user", "content": question},
            ],
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 (fixed https URL)
                payload = json.loads(resp.read().decode())
            text = payload["choices"][0]["message"]["content"].strip()
            return text[:800] or None
        except Exception as exc:  # network, quota, schema – never break the chat
            log.warning("LLM fallback failed: %s", exc)
            return None
