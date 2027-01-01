"""Embedding providers. All return L2-normalized float32 vectors, so cosine similarity
equals the dot product and Chroma's cosine distance = 1 - similarity."""
import hashlib
import logging
import re
from typing import Protocol

import numpy as np

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    name: str  # identifies the vector space; used to name the Chroma collection
    dim: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


class SentenceTransformerEmbedder:
    """Real semantic embeddings (default: all-MiniLM-L6-v2, 384-dim).

    Note: MiniLM truncates input at 256 word-pieces, which is one reason chunks stay ~800 chars.
    """

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # heavy import, lazy

        logger.info("Loading embedding model %s", model_name)
        self._model = SentenceTransformer(model_name)
        self.name = model_name
        dimension = getattr(self._model, "get_embedding_dimension", None)
        self.dim = int((dimension or self._model.get_sentence_embedding_dimension)())

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        vecs = self._model.encode(texts, batch_size=32, normalize_embeddings=True,
                                  convert_to_numpy=True, show_progress_bar=False)
        return vecs.astype(np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_documents([text])[0]


class HashEmbedder:
    """Deterministic bag-of-words feature hashing. NOT semantic: it only captures word
    overlap. Exists so tests and offline smoke runs can exercise the real pipeline
    without downloading a model. Never use it to judge answer quality."""

    name = "hash-bow-384"
    dim = 384
    _token = re.compile(r"[a-z0-9]+")

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for tok in self._token.findall(text.lower()):
            h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big")
            v[h % self.dim] += 1.0
        norm = np.linalg.norm(v)
        return v / norm if norm else v

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text)


def build_embedder(provider: str, model_name: str) -> Embedder:
    if provider == "hash":
        logger.warning("Using HashEmbedder (lexical, non-semantic). Test/offline use only.")
        return HashEmbedder()
    return SentenceTransformerEmbedder(model_name)
