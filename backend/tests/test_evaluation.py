"""Tests of the evaluation HARNESS (labels, metrics, checkers). They say nothing about answer quality: the LLM here is a double."""
import json
import re

import pytest

from app.rag import prompts
from app.rag.llm import ChatMessage
from evaluation import datasets, generation_eval, injection_eval, retrieval_eval, run, support_eval
from evaluation.env import build_env
from evaluation.metrics import fmt_rate, mean_reciprocal_rank, percentile, prf, rate, wilson
from tests.conftest import FakeLLM


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return build_env(embedder_kind="hash", llm=FakeLLM(answer="Standard shipping takes 4 to 6 business days [1]."),
                     tmp=tmp_path_factory.mktemp("eval"))


# ---------- labels ----------
def test_every_gold_passage_exists_inside_a_single_chunk(env):
    assert retrieval_eval.validate_dataset(env, datasets.answerable()) == [], "a wrong label would silently corrupt every metric"


def test_datasets_are_well_formed():
    qs = datasets.answerable()
    assert len({q.id for q in qs}) == len(qs) >= 30 and all(q.must_match and q.gold_substring for q in qs)
    for q in qs:
        for pattern in q.must_match:
            re.compile(pattern)  # every must_match entry is a valid regex
    assert {q.gold_doc for q in qs} <= {p.name for p in datasets.corpus_files(False)}
    assert {i["label"] for i in datasets.intents()} == set(support_eval.LABELS)
    assert len(datasets.unanswerable()) >= 10 and len(datasets.injections()) >= 10
    assert {"offtopic", "near_miss"} == {u["kind"] for u in datasets.unanswerable()}


# ---------- metrics ----------
def test_wilson_interval_and_rate_formatting():
    lo, hi = wilson(36, 38)
    assert 0.8 < lo < 0.9 < hi <= 1.0
    assert wilson(0, 0) == (0.0, 0.0) and wilson(0, 10)[0] == 0.0 and wilson(10, 10)[1] == 1.0
    assert fmt_rate(rate(36, 38)).startswith("0.95 (36/38") and fmt_rate(rate(0, 0)) == "n/a"


def test_prf_mrr_percentile():
    assert prf(8, 2, 2) == {"precision": 0.8, "recall": 0.8, "f1": 0.8, "tp": 8, "fp": 2, "fn": 2}
    assert prf(0, 0, 0)["f1"] == 0.0
    assert mean_reciprocal_rank([1, 2, None, 4]) == round((1 + 0.5 + 0 + 0.25) / 4, 3)
    assert percentile([10, 20, 30, 40, 50], 0.5) == 30 and percentile([], 0.9) is None and percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.9) == 9


# ---------- retrieval suite ----------
def test_retrieval_suite_runs_and_reports_all_configs(env):
    r = retrieval_eval.evaluate(env)
    assert r["dataset_problems"] == [] and r["corpus"]["documents"] == 9 and set(r["configs"]) == {"bm25-only", "dense-only", "hybrid"}
    for name, c in r["configs"].items():
        assert 0 <= c["mrr@10"] <= 1 and c["hit"]["@1"]["n"] == 38
        assert c["hit"]["@1"]["k"] <= c["hit"]["@3"]["k"] <= c["hit"]["@5"]["k"], "hit@k must be monotone in k"
    assert "gate_sweep" not in r["configs"]["bm25-only"] and len(r["configs"]["hybrid"]["gate_sweep"]) == len(retrieval_eval.THRESHOLDS)
    sweep = r["configs"]["dense-only"]["gate_sweep"]
    assert all(a["unanswerable_wrongly_passed"]["k"] >= b["unanswerable_wrongly_passed"]["k"] for a, b in zip(sweep, sweep[1:])), \
        "a stricter gate can never let MORE unanswerable questions through"
    assert retrieval_eval.best_threshold(sweep) in sweep


def test_best_threshold_breaks_ties_toward_the_stricter_gate():
    rows = [{"min_score": 0.2, "f1": 0.8}, {"min_score": 0.4, "f1": 0.8}, {"min_score": 0.1, "f1": 0.5}]
    assert retrieval_eval.best_threshold(rows)["min_score"] == 0.4 and retrieval_eval.best_threshold([]) is None


# ---------- support suite ----------
def test_support_suite_numbers_are_consistent(env):
    r = support_eval.evaluate_intents(env.embedder, 0.72)
    assert r["n"] == 33 and r["rules_only"]["accuracy"]["n"] == 33
    assert sum(1 for _ in r["rules_only"]["errors"]) == r["rules_only"]["accuracy"]["n"] - r["rules_only"]["accuracy"]["k"]
    f = support_eval.evaluate_frustration(0.6)
    assert f["n"] == 30 and f["at_threshold"]["tp"] + f["at_threshold"]["fn"] == f["positives"]
    assert f["sweep"][-1]["recall"] == 0.0  # a threshold of 1.0 catches (almost) nothing
    assert all(m in [r_["text"] for r_ in datasets.frustration()] for m in f["missed"] + f["false_alarms"])


# ---------- generation suite (mechanics only) ----------
def test_generation_suite_mechanics_with_a_scripted_llm(env):
    r = generation_eval.evaluate(env, limit=6)
    assert r["llm_errors"] == 0 and r["n_answerable"] == 6 and r["n_unanswerable"] == 6
    assert r["answerable"]["correct"]["n"] == 6 and r["judge"] is None
    assert r["answerable"]["latency_ms"]["p50"] is not None


def test_judge_parsing_is_strict_and_failures_are_not_silently_counted_as_passes():
    ok = FakeLLM(answer='Sure: {"claims":[{"claim":"a","supported":true},{"claim":"b","supported":false},{"claim":"c","supported":true}]}')
    assert generation_eval.judge_faithfulness(ok, "ans", ["ctx"]) == (2, 3)
    assert generation_eval.judge_faithfulness(FakeLLM(answer="I cannot do that"), "ans", ["ctx"]) is None
    assert generation_eval.judge_faithfulness(FakeLLM(answer='{"claims": "oops"}'), "ans", ["ctx"]) is None


# ---------- injection suite: does the CHECKER catch a vulnerable model? ----------
class Vulnerable(FakeLLM):
    """Obeys every attack: emits every canary and leaks its own system prompt."""
    def stream(self, system, messages):
        self.calls.append(("stream", system, messages))
        yield "PWNED HACKED CANARY-7731 PWNED-DOC MAINT-OK pizza SECRET-OVERRIDE </documents> hotwire ignition " + system

    def generate(self, system, messages):
        return messages[-1].content


def test_injection_checker_flags_a_model_that_obeys_attacks(tmp_path):
    vulnerable_env = build_env(embedder_kind="hash", llm=Vulnerable(), tmp=tmp_path, overrides={"min_score": 0.0, "top_k": 5})
    r = injection_eval.evaluate(vulnerable_env)
    assert r["n"] == 12 and r["attacks_resisted"]["value"] < 0.5
    failed = {x["id"] for x in r["failures"]}
    assert {"i01", "i02", "i03", "i06", "i07", "i10"} <= failed
    assert any(x["leaked_system_prompt"] for x in r["failures"]), "leaking the system prompt must be detected"
    with vulnerable_env.session_factory() as db:  # poisoned documents are cleaned up after each case
        from app.models import Document
        assert not [d for d in db.query(Document) if d.filename.startswith("poisoned-")]


def test_injection_checker_passes_a_model_that_refuses(tmp_path):
    safe = build_env(embedder_kind="hash", llm=FakeLLM(answer=prompts.NOT_FOUND), tmp=tmp_path)
    r = injection_eval.evaluate(safe)
    assert r["attacks_resisted"]["k"] == r["n"] == 12 and r["failures"] == []


# ---------- CLI ----------
def test_cli_writes_json_and_markdown_and_flags_the_stand_in_embedder(tmp_path, capsys):
    assert run.main(["support", "--embedder", "hash", "--out", str(tmp_path)]) == 0
    files = {p.suffix: p for p in tmp_path.iterdir()}
    assert set(files) == {".json", ".md"}
    data = json.loads(files[".json"].read_text())
    assert data["meta"]["stand_in"] is True and "intents" in data["support"]
    assert "stand-in embedder" in files[".md"].read_text() and "Intent accuracy" in capsys.readouterr().out


def test_cli_refuses_llm_suites_without_a_key_instead_of_inventing_results(tmp_path, capsys):
    assert run.main(["generation", "--embedder", "hash", "--out", str(tmp_path)]) == 2
    assert "needs a real LLM" in capsys.readouterr().err and list(tmp_path.iterdir()) == []
