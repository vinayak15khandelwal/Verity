"""Exact-match answer cache.

Why: free-tier LLM quotas are small, and many customers ask the same first question. Why it is safe:
the key hashes the normalized question TOGETHER WITH a fingerprint of everything that influences the
answer: which documents are indexed (their content hashes), the embedding model, chunking, top-k, the
similarity threshold, the LLM model and the system prompt. Upload, delete or reconfigure anything and old
keys can no longer match, so there is no manual invalidation to forget.

Scope: only standalone first-turn questions (no history), only answers with at least one citation.
Abstentions are not cached (they are cheap) and follow-ups are not cached (they depend on the history).
Limit: exact match only; "refund time?" and "how long do refunds take?" are different keys.
"""
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import AnswerCache as AnswerCacheRow  # the table; AnswerCache below is the service
from app.models import Document
from app.rag.prompts import SYSTEM_PROMPT


@dataclass(frozen=True)
class CacheEntry:
    answer: str
    sources: list
    cited: list


def normalize_question(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip().lower()).rstrip("?!. ")


class AnswerCache:
    def __init__(self, settings: Settings):
        self._s = settings
        llm_model = settings.gemini_model if settings.llm_provider == "gemini" else settings.openai_model
        self._config_fp = "|".join(str(x) for x in (
            settings.embedding_model, settings.chunk_size, settings.chunk_overlap, settings.top_k,
            settings.min_score, settings.llm_provider, llm_model,
            hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:12]))

    @property
    def enabled(self) -> bool:
        return self._s.cache_enabled

    def kb_version(self, db: Session) -> str:
        shas = sorted(db.scalars(select(Document.sha256).where(Document.status == "ready")))
        return hashlib.sha256("\n".join(shas).encode()).hexdigest()

    def key(self, db: Session, question: str) -> str:
        raw = f"{self.kb_version(db)}|{self._config_fp}|{normalize_question(question)}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def get(self, db: Session, key: str) -> CacheEntry | None:
        row = db.get(AnswerCacheRow, key)
        if row is None:
            return None
        created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - created > timedelta(hours=self._s.cache_ttl_hours):
            return None
        row.hit_count += 1
        return CacheEntry(row.answer, row.sources, row.cited)

    def put(self, db: Session, key: str, question: str, answer: str, sources: list, cited: list) -> None:
        db.merge(AnswerCacheRow(key=key, question=question, answer=answer, sources=sources, cited=cited,
                             hit_count=0, created_at=datetime.now(timezone.utc)))
