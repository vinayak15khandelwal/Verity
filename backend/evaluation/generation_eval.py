"""End-to-end answer evaluation. REQUIRES A REAL LLM (and the real embedder for meaningful numbers).

Deterministic checks (cheap, reproducible, no judge noise):
  * correctness   - every regex in `must_match` appears in the answer (key facts such as "45", "30 minutes")
  * grounded cite - the answer cites a source from the gold document
  * abstention    - answerable questions should not abstain; unanswerable ones should
  * figures       - the answer contains no number absent from its sources (rag/grounding.py)
Optional LLM judge (noisy, biased toward fluent text; use for comparison, not as truth): faithfulness = share of the answer's
claims a judge model says are supported by the retrieved passages.
"""
from collections.abc import Callable

import json
import re

from app.container import Container
from app.errors import LLMError
from app.rag.llm import ChatMessage, LLMClient
from app.rag.pipeline import ChatEvent
from evaluation import datasets
from evaluation.env import make_user
from evaluation.metrics import percentile, rate

JUDGE_SYSTEM = ("You check whether an answer is fully supported by the given passages. Break the ANSWER into its factual claims. "
                "For each claim say whether the PASSAGES support it. Reply with JSON only: "
                '{"claims":[{"claim":"...","supported":true}]}')


def judge_faithfulness(judge: LLMClient, answer: str, passages: list[str]) -> tuple[int, int] | None:
    prompt = "PASSAGES:\n" + "\n---\n".join(passages) + f"\n\nANSWER:\n{answer}"
    try:
        raw = judge.generate(JUDGE_SYSTEM, [ChatMessage("user", prompt)])
        data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))  # type: ignore[union-attr]
        claims = data["claims"]
        return sum(1 for c in claims if c.get("supported") is True), len(claims)
    except (LLMError, ValueError, KeyError, AttributeError, TypeError):
        return None  # an unparseable judgement is excluded, and counted in `judge_failures`


def ask(container: Container, user, question: str) -> dict:
    turn = container.chat.start_turn(user, question, None)
    answer, sources, done, error = [], [], {}, None
    for e in container.chat.run_turn(turn):  # type: ChatEvent
        if e.type == "token":
            answer.append(e.data["text"])
        elif e.type == "sources":
            sources = e.data["sources"]
        elif e.type == "done":
            done = e.data
        elif e.type == "error":
            error = e.data["message"]
    return {"answer": "".join(answer).strip(), "sources": sources, "done": done, "error": error}


def evaluate(container: Container, judge: LLMClient | None = None, limit: int | None = None,
             *, pace: Callable[[], None] | None = None) -> dict:
    qs, neg = datasets.answerable()[:limit], datasets.unanswerable()[:limit]
    user = make_user(container)
    rows, errors = [], 0
    for q in qs:
        if pace:
            pace()
        r = ask(container, user, q.question)
        if r["error"]:
            errors += 1
            continue
        cited_docs = {s["filename"] for s in r["sources"] if s["cited"]}
        if judge and not r["done"]["abstained"] and pace:
            pace()
        rows.append({"id": q.id, "kind": q.kind, "abstained": r["done"]["abstained"], "latency_ms": r["done"]["latency_ms"],
                     "correct": all(re.search(p, r["answer"], re.I) for p in q.must_match) and not r["done"]["abstained"],
                     "cites_gold": q.gold_doc in cited_docs, "flagged": bool(r["done"].get("unsupported_numbers")),
                     "timings": r["done"].get("timings", {}), "answer": r["answer"],
                     "faith": judge_faithfulness(judge, r["answer"], [s["text"] for s in r["sources"]]) if judge and not r["done"]["abstained"] else None})
    neg_rows = []
    for n in neg:
        if pace:
            pace()
        r = ask(container, user, n["question"])
        if r["error"]:
            errors += 1
            continue
        neg_rows.append({"id": n["id"], "kind": n["kind"], "abstained": r["done"]["abstained"], "answer": r["answer"]})
    judged = [x["faith"] for x in rows if x["faith"]]
    return {
        "n_answerable": len(rows), "n_unanswerable": len(neg_rows), "llm_errors": errors,
        "answerable": {"correct": rate(sum(x["correct"] for x in rows), len(rows)),
                       "false_abstention": rate(sum(x["abstained"] for x in rows), len(rows)),
                       "cites_gold_doc": rate(sum(x["cites_gold"] for x in rows), len(rows)),
                       "answers_with_unsupported_numbers": rate(sum(x["flagged"] for x in rows), len(rows)),
                       "latency_ms": {"p50": percentile([x["latency_ms"] for x in rows], 0.5), "p90": percentile([x["latency_ms"] for x in rows], 0.9)}},
        "unanswerable": {"correctly_abstained": rate(sum(x["abstained"] for x in neg_rows), len(neg_rows)),
                         "answered_anyway": [x["id"] for x in neg_rows if not x["abstained"]]},
        "judge": None if not judge else {"faithfulness_claims_supported": rate(sum(a for a, _ in judged), sum(b for _, b in judged)),
                                         "judge_failures": sum(1 for x in rows if judge and not x["abstained"] and x["faith"] is None)},
        "wrong_answers": [{"id": x["id"], "answer": x["answer"][:300]} for x in rows if not x["correct"]],
    }
