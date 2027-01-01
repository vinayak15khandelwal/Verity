"""Optional second-stage reranking with a cross-encoder.

A bi-encoder (our embedder) encodes query and chunk separately, which is fast but coarse. A cross-encoder reads
the (query, chunk) pair together and scores relevance directly, which is slower but usually more accurate, so it
is applied only to the few fused candidates. Off by default until the evaluation shows it helps your documents.
"""
import logging
from typing import Protocol

logger = logging.getLogger(__name__)


class Reranker(Protocol):
    def rerank(self, query: str, items: list[tuple[str, str]]) -> list[str]:
        """items: (chunk_id, text). Returns chunk ids ordered best-first."""


class CrossEncoderReranker:
    def __init__(self, model_name: str):
        from sentence_transformers import CrossEncoder  # heavy import, lazy

        logger.info("Loading cross-encoder %s", model_name)
        self._model = CrossEncoder(model_name)

    def rerank(self, query: str, items: list[tuple[str, str]]) -> list[str]:
        if not items:
            return []
        scores = self._model.predict([(query, text) for _, text in items])
        order = sorted(range(len(items)), key=lambda i: -float(scores[i]))
        return [items[i][0] for i in order]
