"""Vector index backed by an embedded, persistent ChromaDB collection (HNSW, cosine).

Chroma stores only (chunk_id, vector, document_id). Text lives in SQLite. The collection
name encodes the embedding model, so vectors from different models are never mixed.
"""
import logging
import re
from dataclasses import dataclass

import chromadb
import numpy as np
from chromadb.config import Settings as ChromaSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VectorHit:
    chunk_id: str
    score: float  # cosine similarity in [-1, 1]; typically 0..1 for text


def collection_name_for(embedder_name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", embedder_name).strip("-")[-50:]
    return f"chunks_{slug}"


class ChromaVectorStore:
    def __init__(self, path: str, collection_name: str):
        self._client = chromadb.PersistentClient(path=path, settings=ChromaSettings(anonymized_telemetry=False))
        self._collection = self._client.get_or_create_collection(
            collection_name, metadata={"hnsw:space": "cosine"}
        )
        self.collection_name = collection_name

    def count(self) -> int:
        return self._collection.count()

    def add(self, chunk_ids: list[str], document_id: str, vectors: np.ndarray) -> None:
        if not chunk_ids:
            return
        self._collection.add(
            ids=chunk_ids,
            embeddings=vectors.tolist(),
            metadatas=[{"document_id": document_id} for _ in chunk_ids],
        )

    def search(self, query_vector: np.ndarray, top_k: int) -> list[VectorHit]:
        total = self._collection.count()
        if total == 0:
            return []
        res = self._collection.query(
            query_embeddings=[query_vector.tolist()],
            n_results=min(top_k, total),
            include=["distances"],
        )
        # Chroma returns cosine *distance* (1 - similarity); convert back.
        return [VectorHit(cid, 1.0 - dist) for cid, dist in zip(res["ids"][0], res["distances"][0])]

    def get_vectors(self, chunk_ids: list[str]) -> dict[str, np.ndarray]:
        """Stored vectors for specific chunks (used to give keyword-only candidates a dense score)."""
        if not chunk_ids:
            return {}
        res = self._collection.get(ids=chunk_ids, include=["embeddings"])
        return {cid: np.asarray(vec, dtype=np.float32) for cid, vec in zip(res["ids"], res["embeddings"])}

    def delete_document(self, document_id: str) -> None:
        self._collection.delete(where={"document_id": document_id})

    def reset(self) -> None:
        """Drop all vectors (used by reindex)."""
        self._client.delete_collection(self.collection_name)
        self._collection = self._client.get_or_create_collection(
            self.collection_name, metadata={"hnsw:space": "cosine"}
        )
