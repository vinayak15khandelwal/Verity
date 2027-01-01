"""Retrieval evaluation: does the right passage come back, and where should the abstention threshold sit?

A chunk is "correct" for a question if it contains the question's gold passage (whitespace/case-insensitive). Metrics:
hit@k (a correct chunk is in the top k), MRR (reciprocal rank of the first correct chunk), and a threshold sweep over the
relevance gate: how many answerable questions still get through vs how many unanswerable ones are correctly rejected.
"""
from collections import defaultdict

from sqlalchemy import select

from app.container import Container
from app.models import Chunk, Document
from app.rag.lexical import LexicalIndexManager
from app.rag.retrieval import Retriever
from evaluation import datasets
from evaluation.metrics import mean_reciprocal_rank, prf, rate

KS = (1, 3, 5)
THRESHOLDS = [round(0.05 * i, 2) for i in range(1, 15)]


def validate_dataset(container: Container, questions: list[datasets.Answerable]) -> list[str]:
    """Every gold passage must exist inside a single chunk, otherwise the label itself is wrong."""
    with container.session_factory() as db:
        chunks = [datasets.norm(t) for t in db.scalars(select(Chunk.text))]
    return [f"{q.id}: gold passage not found in any single chunk: {q.gold_substring!r}" for q in questions
            if not any(datasets.norm(q.gold_substring) in c for c in chunks)]


def _rank(texts: list[str], gold: str) -> int | None:
    g = datasets.norm(gold)
    return next((i for i, t in enumerate(texts, 1) if g in datasets.norm(t)), None)


def _bm25_ranked(container: Container, query: str, n: int) -> list[str]:
    with container.session_factory() as db:
        ids = [cid for cid, _ in LexicalIndexManager().ensure(db).search(query, n)]
        by_id = dict(db.execute(select(Chunk.id, Chunk.text).where(Chunk.id.in_(ids))).all()) if ids else {}
    return [by_id[i] for i in ids if i in by_id]


def configs(container: Container, include_rerank: bool) -> dict[str, callable]:
    s = container.settings
    out = {}

    def mk(update: dict, reranker=None):
        r = Retriever(container.embedder, container.store, s.model_copy(update=update), LexicalIndexManager(), reranker)

        def run(q: str, k: int):
            with container.session_factory() as db:
                return r.candidates(db, q, k)
        return r, run

    out["bm25-only"] = (None, lambda q, k: [type("C", (), {"text": t, "score": 0.0, "lexical_coverage": 1.0})() for t in _bm25_ranked(container, q, k)])
    out["dense-only"] = mk({"retrieval_mode": "dense"})
    out["hybrid"] = mk({"retrieval_mode": "hybrid"})
    if include_rerank:
        from app.rag.rerank import CrossEncoderReranker
        out["hybrid+rerank"] = mk({"retrieval_mode": "hybrid", "rerank_candidates": 10}, CrossEncoderReranker(s.reranker_model))
    return out


def evaluate(container: Container, include_rerank: bool = False) -> dict:
    qs, neg = datasets.answerable(), datasets.unanswerable()
    report: dict = {"dataset_problems": validate_dataset(container, qs), "n_answerable": len(qs), "n_unanswerable": len(neg), "configs": {}}
    with container.session_factory() as db:
        report["corpus"] = {"documents": db.query(Document).count(), "chunks": db.query(Chunk).count()}
    for name, (retriever, run) in configs(container, include_rerank).items():
        ranks, by_kind = [], defaultdict(list)
        for q in qs:
            texts = [c.text for c in run(q.question, max(KS) * 2)]
            rk = _rank(texts, q.gold_substring)
            ranks.append(rk)
            by_kind[q.kind].append(rk)
        entry = {"hit": {f"@{k}": rate(sum(1 for r in ranks if r and r <= k), len(ranks)) for k in KS},
                 "mrr@10": mean_reciprocal_rank([r if r and r <= 10 else None for r in ranks]),
                 "hit@3_by_kind": {kind: rate(sum(1 for r in rs if r and r <= 3), len(rs)) for kind, rs in sorted(by_kind.items())},
                 "missed_at_3": [q.id for q, r in zip(qs, ranks) if not (r and r <= 3)]}
        if retriever is not None:  # the abstention gate only exists for the dense / hybrid pipelines
            entry["gate_sweep"] = sweep(retriever, run, qs, neg)
        report["configs"][name] = entry
    return report


def sweep(retriever: Retriever, run, qs, neg, top_k: int = 5) -> list[dict]:
    """For each min_score: positives = answerable questions that pass the gate WITH the gold chunk kept; negatives = unanswerable
    questions that are (wrongly) let through. Reported as end-to-end retrieval success vs false answers."""
    cache = {q.id: run(q.question, top_k) for q in qs}
    ncache = {n["id"]: run(n["question"], top_k) for n in neg}
    rows = []
    for t in THRESHOLDS:
        kept = lambda cands: [c for c in cands if retriever.passes_gate(c, t)]  # noqa: E731
        ok = sum(1 for q in qs if _rank([c.text for c in kept(cache[q.id])], q.gold_substring))
        passed = sum(1 for q in qs if kept(cache[q.id]))
        false_answers = sum(1 for n in neg if kept(ncache[n["id"]]))
        tp, fp, fn = ok, false_answers, len(qs) - ok
        rows.append({"min_score": t, "answerable_with_gold_kept": rate(ok, len(qs)), "answerable_passed_gate": rate(passed, len(qs)),
                     "unanswerable_wrongly_passed": rate(false_answers, len(neg)), **{k: v for k, v in prf(tp, fp, fn).items() if k == "f1"}})
    return rows


def best_threshold(rows: list[dict]) -> dict | None:
    """Highest F1; ties broken toward the HIGHER threshold (the safer, more abstention-prone choice)."""
    return max(rows, key=lambda r: (r["f1"], r["min_score"])) if rows else None
