"""Evaluation of the rule/heuristic components. These do not depend on the LLM, so they can be measured anywhere. With the
HashEmbedder the embedding fallback is NOT representative of MiniLM; compare `rules_only` for a model-independent number."""
from collections import Counter

from app.rag.embeddings import Embedder
from app.support.frustration import frustration_score
from app.support.intents import IntentClassifier
from evaluation import datasets
from evaluation.metrics import prf, rate

LABELS = ("greeting", "thanks", "human_request", "question")


def _intent_eval(classifier: IntentClassifier, rows: list[dict]) -> dict:
    pred = [(r, classifier.classify(r["text"])) for r in rows]
    correct = sum(1 for r, p in pred if p.intent == r["label"])
    per_class = {}
    for label in LABELS:
        tp = sum(1 for r, p in pred if p.intent == label and r["label"] == label)
        fp = sum(1 for r, p in pred if p.intent == label and r["label"] != label)
        fn = sum(1 for r, p in pred if p.intent != label and r["label"] == label)
        per_class[label] = prf(tp, fp, fn)
    return {"accuracy": rate(correct, len(rows)), "per_class": per_class,
            "confusion": dict(Counter((r["label"], p.intent) for r, p in pred if p.intent != r["label"])).__repr__(),
            "errors": [{"text": r["text"], "expected": r["label"], "got": p.intent, "method": p.method} for r, p in pred if p.intent != r["label"]]}


def evaluate_intents(embedder: Embedder, min_score: float) -> dict:
    rows = datasets.intents()
    return {"rules_only": _intent_eval(IntentClassifier(embedder, 2.0), rows),  # similarity can never reach 2.0 -> rules only
            "rules_plus_embedding": _intent_eval(IntentClassifier(embedder, min_score), rows), "n": len(rows)}


def evaluate_frustration(threshold: float) -> dict:
    rows = datasets.frustration()
    scored = [(r, frustration_score(r["text"])) for r in rows]

    def at(t: float) -> dict:
        tp = sum(1 for r, s in scored if s >= t and r["frustrated"])
        fp = sum(1 for r, s in scored if s >= t and not r["frustrated"])
        fn = sum(1 for r, s in scored if s < t and r["frustrated"])
        return prf(tp, fp, fn)

    return {"n": len(rows), "positives": sum(r["frustrated"] for r in rows), "at_threshold": {"threshold": threshold, **at(threshold)},
            "sweep": [{"threshold": t, **at(t)} for t in (0.2, 0.35, 0.5, 0.6, 0.8, 1.0)],
            "missed": [r["text"] for r, s in scored if s < threshold and r["frustrated"]],
            "false_alarms": [r["text"] for r, s in scored if s >= threshold and not r["frustrated"]]}
