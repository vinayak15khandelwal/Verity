import logging
import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chunk, Document
from app.rag.embeddings import Embedder
from app.rag.vectorstore import ChromaVectorStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    filename: str
    page_start: int | None
    page_end: int | None
    text: str
    score: float


class Retriever:
    """query text -> embed -> ANN search -> join with SQLite -> drop below threshold."""

    def __init__(self, embedder: Embedder, store: ChromaVectorStore):
        self._embedder = embedder
        self._store = store

    def retrieve(self, db: Session, query: str, top_k: int, min_score: float) -> list[RetrievedChunk]:
        t0 = time.perf_counter()
        hits = self._store.search(self._embedder.embed_query(query), top_k)
        if not hits:
            return []
        rows = db.execute(
            select(Chunk, Document.filename)
            .join(Document, Chunk.document_id == Document.id)
            .where(Chunk.id.in_([h.chunk_id for h in hits]))
        ).all()
        by_id = {c.id: (c, fn) for c, fn in rows}
        out: list[RetrievedChunk] = []
        for h in hits:  # hits are already ranked best-first
            if h.chunk_id not in by_id:
                logger.warning("Vector %s has no SQLite row (orphan); run reindex", h.chunk_id)
                continue
            if h.score < min_score:
                continue
            c, fn = by_id[h.chunk_id]
            out.append(RetrievedChunk(c.id, c.document_id, fn, c.page_start, c.page_end, c.text, round(h.score, 4)))
        logger.info("retrieval q=%r hits=%d kept=%d top=%.3f %.0fms", query[:80], len(hits), len(out),
                    hits[0].score, (time.perf_counter() - t0) * 1000)
        return out
