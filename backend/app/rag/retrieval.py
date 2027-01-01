import logging
import time
from dataclasses import dataclass

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Chunk, Document
from app.rag.embeddings import Embedder
from app.rag.lexical import LexicalIndexManager, query_terms
from app.rag.rerank import Reranker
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
    score: float                    # dense cosine similarity between query and chunk (always filled in)
    lexical_coverage: float = 0.0   # share of the query's content words found in the chunk (hybrid mode)
    via: str = "dense"              # which retriever(s) surfaced it: dense | lexical | both


class Retriever:
    """query -> [dense ANN + BM25] -> Reciprocal Rank Fusion -> (optional rerank) -> relevance gate -> top-k.

    Reciprocal Rank Fusion scores a chunk by sum(1 / (rrf_k + rank)) over the rankings it appears in. It needs no
    score calibration between the two retrievers, which is why it is the usual way to combine them.
    """

    def __init__(self, embedder: Embedder, store: ChromaVectorStore, settings: Settings,
                 lexical: LexicalIndexManager | None = None, reranker: Reranker | None = None):
        self._embedder, self._store, self._s = embedder, store, settings
        self._lexical, self._reranker = lexical, reranker

    @property
    def hybrid(self) -> bool:
        return self._s.retrieval_mode == "hybrid" and self._lexical is not None

    def candidates(self, db: Session, query: str, top_k: int) -> list[RetrievedChunk]:
        """Ranked candidates BEFORE the relevance gate (the evaluation harness sweeps thresholds over these)."""
        qvec = self._embedder.embed_query(query)
        pool = top_k * self._s.candidate_multiplier if (self.hybrid or self._reranker) else top_k
        dense = self._store.search(qvec, pool)
        dense_score = {h.chunk_id: h.score for h in dense}
        dense_ids = [h.chunk_id for h in dense]

        terms: list[str] = []
        lexical_ids: list[str] = []
        index = None
        if self.hybrid:
            index = self._lexical.ensure(db)  # type: ignore[union-attr]
            terms = query_terms(query)
            lexical_ids = [cid for cid, _ in index.search(query, pool)]
            fused: dict[str, float] = {}
            for ids in (dense_ids, lexical_ids):
                for rank, cid in enumerate(ids, start=1):
                    fused[cid] = fused.get(cid, 0.0) + 1.0 / (self._s.rrf_k + rank)
            # Exact ties are common with small pools. Break them deterministically (never by random id first): the dense
            # rank wins because the relevance gate is built on its score, then the keyword rank, then the id.
            d_rank = {cid: i for i, cid in enumerate(dense_ids)}
            l_rank = {cid: i for i, cid in enumerate(lexical_ids)}
            big = len(dense_ids) + len(lexical_ids) + 1
            ranked = sorted(fused, key=lambda c: (-round(fused[c], 12), d_rank.get(c, big), l_rank.get(c, big), c))
        else:
            ranked = dense_ids
        limit = max(top_k, self._s.rerank_candidates) if self._reranker else top_k
        ranked = ranked[:limit]
        if not ranked:
            return []

        missing = [c for c in ranked if c not in dense_score]  # found by keywords only: compute their cosine
        if missing:
            for cid, vec in self._store.get_vectors(missing).items():
                dense_score[cid] = float(np.dot(vec, qvec))
        rows = db.execute(select(Chunk, Document.filename).join(Document, Chunk.document_id == Document.id)
                          .where(Chunk.id.in_(ranked))).all()
        by_id = {c.id: (c, fn) for c, fn in rows}
        ranked = [c for c in ranked if c in by_id or logger.warning("Vector %s has no SQLite row (orphan); run reindex", c)]
        if self._reranker:
            ranked = self._reranker.rerank(query, [(c, by_id[c][0].text) for c in ranked])

        dset, lset = set(dense_ids), set(lexical_ids)
        out = []
        for cid in ranked:
            c, fn = by_id[cid]
            via = "both" if cid in dset and cid in lset else ("lexical" if cid in lset else "dense")
            cov = round(index.coverage(terms, cid), 3) if index is not None else 0.0
            out.append(RetrievedChunk(c.id, c.document_id, fn, c.page_start, c.page_end, c.text,
                                      round(dense_score.get(cid, 0.0), 4), cov, via))
        return out

    def passes_gate(self, c: RetrievedChunk, min_score: float) -> bool:
        if c.score >= min_score:
            return True
        return self.hybrid and c.lexical_coverage >= self._s.lexical_rescue_coverage

    def retrieve(self, db: Session, query: str, top_k: int, min_score: float) -> list[RetrievedChunk]:
        t0 = time.perf_counter()
        cands = self.candidates(db, query, top_k)
        kept = [c for c in cands if self.passes_gate(c, min_score)][:top_k]
        logger.info("retrieval mode=%s q=%r cands=%d kept=%d top_dense=%.3f %.0fms", self._s.retrieval_mode, query[:80],
                    len(cands), len(kept), max((c.score for c in cands), default=0.0), (time.perf_counter() - t0) * 1000)
        return kept
