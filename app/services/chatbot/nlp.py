"""Lightweight natural-language matching for the chatbot.

Pure Python (no model downloads, no API cost): text normalisation, a light
stemmer, typo correction against the known vocabulary, and TF-IDF cosine
similarity between the user's message and every example question.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from difflib import get_close_matches

STOPWORDS = frozenset("""
a an the is are am was were be been being to of in on at for from by with and or but if then so
i me my we our you your it its this that these those do does did can could would should will shall
please tell about any some there here what which who whom how when where why just also very really
whats thats its im all have has had
""".split())

# Words that mean the same thing for our domain (mapped before stemming).
SYNONYMS = {
    "visiting": "business", "namecard": "business", "ocr": "scanner", "scan": "scanner",
    "scanning": "scanner", "digitise": "scanner", "digitize": "scanner", "cost": "price",
    "pricing": "price", "fee": "price", "fees": "price", "charges": "price", "charge": "price",
    "signup": "join", "register": "join", "enrol": "join", "enroll": "join", "customise": "customize",
    "personalise": "customize", "personalize": "customize", "colours": "color", "colour": "color",
    "colors": "color", "safe": "security", "secure": "security", "privacy": "security",
    "free": "price", "hello": "hi", "hey": "hi", "salam": "hi", "aoa": "hi", "thx": "thanks", "ty": "thanks",
    "iphone": "ios", "android": "mobile", "human": "person", "agent": "person",
    "someone": "person", "representative": "person", "beta": "early", "launch": "early",
}


def stem(word: str) -> str:
    for suffix, repl in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("ly", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)] + repl
            break
    else:
        if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            word = word[:-1]
    if word.endswith("e") and len(word) > 4:
        word = word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    words = [SYNONYMS.get(w, w) for w in re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))]
    content = [stem(w) for w in words if w not in STOPWORDS]
    # A message made only of stop words ("who are you?") still carries meaning: keep it whole.
    return content or [stem(w) for w in words]


@dataclass
class Match:
    key: str
    score: float


class TfidfIndex:
    """Index of example sentences grouped by key (intent)."""

    def __init__(self, documents: dict[str, list[str]]):
        self._docs: list[tuple[str, Counter]] = []
        df: Counter = Counter()
        for key, sentences in documents.items():
            for sentence in sentences:
                tokens = Counter(tokenize(sentence))
                if tokens:
                    self._docs.append((key, tokens))
                    df.update(tokens.keys())
        n = max(len(self._docs), 1)
        self.idf = {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items()}
        self.vocabulary = sorted(self.idf)
        self._vectors = [(key, self._vector(tokens)) for key, tokens in self._docs]

    def _vector(self, tokens: Counter) -> dict[str, float]:
        vec = {t: (1 + math.log(c)) * self.idf.get(t, 0.0) for t, c in tokens.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    def correct(self, tokens: list[str]) -> list[str]:
        """Map unknown tokens (typos) to the closest known token, if close enough."""
        fixed = []
        for t in tokens:
            if t in self.idf or len(t) < 4:
                fixed.append(t)
            else:
                close = get_close_matches(t, self.vocabulary, n=1, cutoff=0.84)
                fixed.append(close[0] if close else t)
        return fixed

    def rank(self, text: str, top: int = 3) -> list[Match]:
        tokens = self.correct(tokenize(text))
        if not tokens:
            return []
        query = self._vector(Counter(tokens))
        best: dict[str, float] = {}
        for key, vec in self._vectors:
            score = sum(w * vec.get(t, 0.0) for t, w in query.items())
            if score > best.get(key, 0.0):
                best[key] = score
        ranked = sorted(best.items(), key=lambda kv: kv[1], reverse=True)[:top]
        return [Match(k, round(s, 4)) for k, s in ranked]
