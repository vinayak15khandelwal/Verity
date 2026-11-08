import numpy as np

from app.rag.embeddings import HashEmbedder
from app.rag.vectorstore import ChromaVectorStore, collection_name_for


def test_search_ranks_by_cosine_and_scores_are_similarities(tmp_path):
    emb = HashEmbedder()
    store = ChromaVectorStore(str(tmp_path), collection_name_for(emb.name))
    texts = ["refund policy thirty days", "shipping takes five days", "password reset email link"]
    store.add(["c1", "c2", "c3"], "d1", emb.embed_documents(texts))
    hits = store.search(emb.embed_query("how many days for a refund"), top_k=3)
    assert [h.chunk_id for h in hits][0] == "c1"
    assert hits[0].score > hits[-1].score
    assert all(-1.0 <= h.score <= 1.0 for h in hits)
    assert abs(store.search(emb.embed_query(texts[1]), 1)[0].score - 1.0) < 1e-4


def test_empty_store_and_delete_by_document(tmp_path):
    emb = HashEmbedder()
    store = ChromaVectorStore(str(tmp_path), collection_name_for(emb.name))
    assert store.search(emb.embed_query("x"), 5) == []
    store.add(["a"], "d1", emb.embed_documents(["one"]))
    store.add(["b"], "d2", emb.embed_documents(["two"]))
    store.delete_document("d1")
    assert store.count() == 1 and store.search(emb.embed_query("two"), 5)[0].chunk_id == "b"


def test_collection_name_isolated_per_model_and_valid():
    a, b = collection_name_for("sentence-transformers/all-MiniLM-L6-v2"), collection_name_for("hash-bow-384")
    assert a != b and 3 <= len(a) <= 63 and "/" not in a


def test_hash_embedder_vectors_are_unit_length():
    v = HashEmbedder().embed_documents(["some words here", ""])
    assert abs(np.linalg.norm(v[0]) - 1.0) < 1e-5 and np.linalg.norm(v[1]) == 0
