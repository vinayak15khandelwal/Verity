import pytest

from app.rag.lexical import LexicalIndexManager
from app.rag.retrieval import Retriever
from tests.conftest import ADMIN, REFUND_DOC, SHIPPING_DOC

CODE_DOC = ("Pump troubleshooting. Error code E-4412 means the pump motor overheated. Switch the unit off at the wall "
            "and wait ten minutes before restarting it.")


@pytest.fixture
def kb(client):
    for name, text in (("refunds.txt", REFUND_DOC), ("shipping.md", SHIPPING_DOC), ("pump.txt", CODE_DOC)):
        assert client.post("/api/documents", headers=ADMIN, files={"file": (name, text.encode(), "text/plain")}).status_code == 202
    return client.app.state.container


def retriever(c, settings, **update):
    return Retriever(c.embedder, c.store, settings.model_copy(update=update), LexicalIndexManager())


def run(c, r, query, min_score=0.25, top_k=4):
    with c.session_factory() as db:
        return r.retrieve(db, query, top_k, min_score)


def test_exact_code_query_is_rescued_by_keywords_when_the_dense_gate_rejects_it(kb, settings):
    # min_score=0.99 simulates a dense model that scores an opaque code poorly: dense alone must abstain...
    assert run(kb, retriever(kb, settings, retrieval_mode="dense"), "E-4412", min_score=0.99) == []
    # ...while hybrid lets the chunk through on keyword coverage.
    hits = run(kb, retriever(kb, settings, retrieval_mode="hybrid"), "E-4412", min_score=0.99)
    assert [h.filename for h in hits] == ["pump.txt"] and hits[0].lexical_coverage == 1.0 and hits[0].via in ("both", "lexical")


def test_rescue_can_be_disabled_and_irrelevant_queries_still_abstain(kb, settings):
    off = retriever(kb, settings, lexical_rescue_coverage=1.01)
    assert run(kb, off, "E-4412", min_score=0.99) == []
    assert run(kb, retriever(kb, settings), "Volcano tourism itineraries in Iceland", min_score=0.25) == []


def test_every_returned_chunk_has_a_dense_score_even_if_only_keywords_found_it(kb, settings):
    cands = None
    with kb.session_factory() as db:
        cands = retriever(kb, settings).candidates(db, "pump motor overheated E-4412", 3)
    assert cands and all(-1.0 <= c.score <= 1.0 for c in cands)
    assert cands[0].filename == "pump.txt" and cands[0].score > 0


def test_dense_mode_matches_part_two_behaviour(kb, settings):
    r = retriever(kb, settings, retrieval_mode="dense")
    hits = run(kb, r, "How many business days do refunds take to process?")
    assert hits and all(h.lexical_coverage == 0.0 and h.via == "dense" for h in hits)


def test_fusion_combines_both_rankings(kb, settings):
    with kb.session_factory() as db:
        cands = retriever(kb, settings, retrieval_mode="hybrid").candidates(db, "refund policy days", 4)
    assert {c.via for c in cands} <= {"dense", "lexical", "both"} and "both" in {c.via for c in cands}


def test_lexical_index_rebuilds_when_the_knowledge_base_changes(kb, settings, client):
    r = retriever(kb, settings)
    assert run(kb, r, "gift wrapping", min_score=0.99) == []
    client.post("/api/documents", headers=ADMIN, files={"file": ("wrap.txt", b"Gift wrapping costs four dollars per item.", "text/plain")})
    assert [h.filename for h in run(kb, r, "gift wrapping", min_score=0.99)] == ["wrap.txt"]
    doc = next(d for d in client.get("/api/documents", headers=ADMIN).json() if d["filename"] == "wrap.txt")
    client.delete(f"/api/documents/{doc['id']}", headers=ADMIN)
    assert run(kb, r, "gift wrapping", min_score=0.99) == []


def test_reranker_controls_final_order_and_is_given_the_candidates(kb, settings):
    seen = {}

    class ReverseReranker:
        def rerank(self, query, items):
            seen["items"] = items
            return [cid for cid, _ in reversed(items)]

    base = retriever(kb, settings, retrieval_mode="hybrid", rerank_candidates=6)
    with kb.session_factory() as db:
        before = [c.chunk_id for c in base.candidates(db, "refund shipping pump", 6)]
    rr = Retriever(kb.embedder, kb.store, settings.model_copy(update={"rerank_candidates": 6}), LexicalIndexManager(), ReverseReranker())
    with kb.session_factory() as db:
        after = [c.chunk_id for c in rr.candidates(db, "refund shipping pump", 6)]
    assert after == list(reversed(before)) and {cid for cid, _ in seen["items"]} == set(before)


def test_vector_fetch_returns_unit_vectors(kb):
    import numpy as np
    with kb.session_factory() as db:
        from app.models import Chunk
        ids = [c.id for c in db.query(Chunk).limit(3)]
    vecs = kb.store.get_vectors(ids)
    assert set(vecs) == set(ids) and all(abs(np.linalg.norm(v) - 1.0) < 1e-4 for v in vecs.values())
    assert kb.store.get_vectors([]) == {}


def test_a_chunk_found_only_by_keywords_is_surfaced_by_fusion(kb, settings):
    """The reason hybrid exists. The dense retriever counts every word (stopwords included) while BM25 ignores them, so this
    query makes dense rank refunds+shipping, but only the keyword ranking sees the rare code E-4412. Hybrid must surface the
    pump chunk. (Regression test for a mutant that dropped the keyword ranking from the fusion.)"""
    q = "the and to of for is in E-4412"
    with kb.session_factory() as db:
        dense = retriever(kb, settings, retrieval_mode="dense", candidate_multiplier=1).candidates(db, q, 2)
        hybrid = retriever(kb, settings, retrieval_mode="hybrid", candidate_multiplier=1).candidates(db, q, 2)
    assert [c.filename for c in dense] == ["refunds.txt", "shipping.md"]
    assert [c.filename for c in hybrid] == ["refunds.txt", "pump.txt"]
    assert {c.filename: c.via for c in hybrid} == {"refunds.txt": "dense", "pump.txt": "lexical"}


def test_exact_rrf_ties_are_broken_by_dense_rank_not_by_random_ids(kb, settings):
    """pump (keyword rank 2) and shipping (dense rank 2) tie exactly at 1/(k+2). Chunk ids are random UUIDs, so a tie-break on
    id made this flip between runs (found as a flaky test). The dense-ranked chunk must win, every time."""
    q = "E-4412 refund policy days"
    with kb.session_factory() as db:
        r = retriever(kb, settings, retrieval_mode="hybrid", candidate_multiplier=1)
        results = {tuple(c.filename for c in r.candidates(db, q, 2)) for _ in range(3)}
    assert results == {("refunds.txt", "shipping.md")}
