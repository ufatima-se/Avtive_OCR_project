"""Knowledge-base repository: seeds intents from JSON and loads active entries."""
from __future__ import annotations

import json
from pathlib import Path

from ...extensions import db
from ...models import KnowledgeEntry

SEED_FILE = Path(__file__).with_name("knowledge_base.json")


def load_seed() -> list[dict]:
    with SEED_FILE.open(encoding="utf-8") as fh:
        return json.load(fh)["entries"]


def seed_knowledge_base(force: bool = False) -> int:
    """Insert seed entries. Existing (possibly staff-edited) entries are kept unless ``force``."""
    if force:
        KnowledgeEntry.query.delete()
    elif KnowledgeEntry.query.first() is not None:
        return 0
    entries = load_seed()
    for item in entries:
        db.session.add(KnowledgeEntry(
            intent=item["intent"],
            title=item["title"],
            patterns="\n".join(item["patterns"]),
            answer=item["answer"],
            quick_replies="|".join(item.get("quick_replies", [])),
            action=item.get("action", ""),
        ))
    db.session.commit()
    return len(entries)


def active_entries() -> list[KnowledgeEntry]:
    return KnowledgeEntry.query.filter_by(is_active=True).order_by(KnowledgeEntry.id).all()
