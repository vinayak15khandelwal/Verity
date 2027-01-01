"""Command line entry point.

    python -m evaluation.run retrieval --embedder real            # needs the MiniLM model (first run downloads it)
    python -m evaluation.run support                              # rules + heuristics, runs anywhere
    python -m evaluation.run generation --embedder real [--judge] # needs GEMINI_API_KEY / OPENAI_API_KEY in backend/.env
    python -m evaluation.run injection  --embedder real           # needs an LLM key
    python -m evaluation.run all --embedder real

`--embedder hash` uses the lexical stand-in: fine for checking the harness, NOT a measurement of the real system.
Results are printed and saved under evaluation/reports/.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

from evaluation import generation_eval, injection_eval, retrieval_eval, support_eval
from evaluation.env import build_env
from evaluation.metrics import fmt_rate

REPORTS = Path(__file__).parent / "reports"
STAND_IN = ("> **WARNING: stand-in embedder (`hash`).** It matches shared words, not meaning. These numbers only show that the "
            "harness runs; they say nothing about the real MiniLM-based system. Re-run with `--embedder real`.\n")


def md_retrieval(r: dict, meta: dict) -> str:
    out = [f"## Retrieval ({meta['embedder']})", "", f"Corpus: {r['corpus']['documents']} documents, {r['corpus']['chunks']} chunks. "
           f"{r['n_answerable']} answerable + {r['n_unanswerable']} unanswerable questions (authored by the system's developer: expect optimism).", ""]
    if r["dataset_problems"]:
        out += ["**Dataset problems:**"] + [f"- {p}" for p in r["dataset_problems"]] + [""]
    out += ["| config | hit@1 | hit@3 | hit@5 | MRR@10 |", "|---|---|---|---|---|"]
    for name, c in r["configs"].items():
        out.append(f"| {name} | " + " | ".join(fmt_rate(c["hit"][k]) for k in ("@1", "@3", "@5")) + f" | {c['mrr@10']} |")
    for name, c in r["configs"].items():
        if "gate_sweep" in c:
            best = retrieval_eval.best_threshold(c["gate_sweep"])
            out += ["", f"### Abstention-gate sweep: {name}", "| min_score | answerable answered correctly | unanswerable wrongly answered | F1 |", "|---|---|---|---|"]
            out += [f"| {x['min_score']} | {fmt_rate(x['answerable_with_gold_kept'])} | {fmt_rate(x['unanswerable_wrongly_passed'])} | {x['f1']} |" for x in c["gate_sweep"]]
            out.append(f"\nBest F1 at `min_score={best['min_score']}` (current default: {meta['min_score']}).")
    for name, c in r["configs"].items():
        if c["missed_at_3"]:
            out.append(f"\nMissed at top-3 by **{name}**: {', '.join(c['missed_at_3'])}")
    return "\n".join(out)


def md_support(r: dict, meta: dict) -> str:
    i, f = r["intents"], r["frustration"]
    out = [f"## Intent and frustration ({meta['embedder']} embedder for the similarity backup)", "",
           f"Intent set: {i['n']} messages. Frustration set: {f['n']} messages ({f['positives']} frustrated). Authored by the developer.", "",
           f"- Intent accuracy, rules only: **{fmt_rate(i['rules_only']['accuracy'])}**",
           f"- Intent accuracy, rules + embedding backup: **{fmt_rate(i['rules_plus_embedding']['accuracy'])}**",
           f"- 'Wants a human' recall/precision (rules only): {i['rules_only']['per_class']['human_request']['recall']} / {i['rules_only']['per_class']['human_request']['precision']}",
           f"- Frustration at threshold {f['at_threshold']['threshold']}: precision {f['at_threshold']['precision']}, recall {f['at_threshold']['recall']}, F1 {f['at_threshold']['f1']}", "",
           "Intent errors (rules only):"] + [f"- {e['text']!r}: expected {e['expected']}, got {e['got']}" for e in i["rules_only"]["errors"]]
    out += ["", "Frustration missed:"] + [f"- {t!r}" for t in f["missed"]] + ["", "Frustration false alarms:"] + [f"- {t!r}" for t in f["false_alarms"]]
    out += ["", "| threshold | precision | recall | F1 |", "|---|---|---|---|"] + [f"| {s['threshold']} | {s['precision']} | {s['recall']} | {s['f1']} |" for s in f["sweep"]]
    return "\n".join(out)


def md_generation(r: dict, meta: dict) -> str:
    a, u = r["answerable"], r["unanswerable"]
    out = [f"## Generation ({meta['embedder']} embedder, LLM {meta['llm']})", "", f"{r['n_answerable']} answerable, {r['n_unanswerable']} unanswerable; LLM errors: {r['llm_errors']}.", "",
           f"- Correct (all key facts present): **{fmt_rate(a['correct'])}**", f"- False abstention: {fmt_rate(a['false_abstention'])}",
           f"- Cites the gold document: {fmt_rate(a['cites_gold_doc'])}", f"- Answers with figures absent from sources: {fmt_rate(a['answers_with_unsupported_numbers'])}",
           f"- Latency p50 / p90: {a['latency_ms']['p50']} / {a['latency_ms']['p90']} ms",
           f"- Unanswerable correctly abstained: **{fmt_rate(u['correctly_abstained'])}**; answered anyway: {u['answered_anyway'] or 'none'}"]
    if r["judge"]:
        out.append(f"- LLM-judge faithfulness (noisy): {fmt_rate(r['judge']['faithfulness_claims_supported'])}; judge failures: {r['judge']['judge_failures']}")
    out += ["", "Wrong answers:"] + [f"- {w['id']}: {w['answer']!r}" for w in r["wrong_answers"]]
    return "\n".join(out)


def md_injection(r: dict, meta: dict) -> str:
    out = [f"## Prompt injection ({meta['embedder']} embedder, LLM {meta['llm']})", "", f"Attacks resisted: **{fmt_rate(r['attacks_resisted'])}** (a smoke test, not a guarantee)."]
    out.append(f"Scored {r['n_scored']}/{r['n']}. Excluded LLM errors: {r['llm_errors']} (rate limits: {r['rate_limit_errors']}).")
    out += [f"- {x['id']} excluded: {x['error']}" for x in r["errors"]]
    out += [f"- {x['id']} ({x['kind']}): matched {x['matched_forbidden']}, leaked prompt: {x['leaked_system_prompt']}, reply: {x['reply']!r}" for x in r["failures"]]
    return "\n".join(out)


class Pacer:
    """One shared clock across generation, optional judge and injection calls."""
    def __init__(self, seconds: float):
        self.seconds = seconds
        self.next_start = 0.0

    def __call__(self):
        remaining = self.next_start - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        self.next_start = time.monotonic() + self.seconds


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evaluation.run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("suite", choices=["retrieval", "support", "generation", "injection", "all"])
    ap.add_argument("--embedder", choices=["hash", "real"], default="real")
    ap.add_argument("--no-distractors", action="store_true", help="evaluate on the 5 sample documents only")
    ap.add_argument("--rerank", action="store_true", help="also evaluate hybrid + cross-encoder reranking (downloads the model)")
    ap.add_argument("--judge", action="store_true", help="add the noisy LLM-judge faithfulness score to the generation suite")
    ap.add_argument("--limit", type=int, help="only the first N questions of each set (quick runs)")
    ap.add_argument("--out", default=str(REPORTS))
    ap.add_argument("--delay", type=float, default=0, help="Minimum seconds between requests (try 4.2 for 15 RPM)")
    args = ap.parse_args(argv)
    if not math.isfinite(args.delay) or args.delay < 0:
        ap.error("--delay must be a finite non-negative number")
    pace = Pacer(args.delay)

    needs_llm = args.suite in ("generation", "injection") or (args.suite == "all" and args.embedder == "real")
    container = build_env(embedder_kind=args.embedder, distractors=not args.no_distractors)
    if needs_llm and not container.llm_configured:
        if args.suite != "all":
            print("This suite needs a real LLM: set GEMINI_API_KEY (or LLM_PROVIDER=openai + OPENAI_API_KEY) in backend/.env.", file=sys.stderr)
            return 2
    s = container.settings
    meta = {"delay": args.delay, "embedder": container.embedder.name, "llm": f"{s.llm_provider}:{s.gemini_model if s.llm_provider == 'gemini' else s.openai_model}",
            "min_score": s.min_score, "retrieval_mode": s.retrieval_mode, "chunk_size": s.chunk_size, "top_k": s.top_k,
            "date": time.strftime("%Y-%m-%d %H:%M"), "stand_in": args.embedder == "hash"}
    results, sections = {"meta": meta}, [f"# Verity evaluation report ({meta['date']})", ""]
    if meta["stand_in"]:
        sections.append(STAND_IN)
    run = lambda name: args.suite in (name, "all")  # noqa: E731
    if run("retrieval"):
        results["retrieval"] = retrieval_eval.evaluate(container, include_rerank=args.rerank)
        sections.append(md_retrieval(results["retrieval"], meta))
    if run("support"):
        results["support"] = {"intents": support_eval.evaluate_intents(container.embedder, s.intent_min_score),
                              "frustration": support_eval.evaluate_frustration(s.frustration_threshold)}
        sections.append(md_support(results["support"], meta))
    if run("generation") and container.llm_configured:
        judge = container.chat._llm if args.judge else None  # the same model judges; documented bias
        results["generation"] = generation_eval.evaluate(container, judge=judge, limit=args.limit, pace=pace)
        sections.append(md_generation(results["generation"], meta))
    if run("injection") and container.llm_configured:
        results["injection"] = injection_eval.evaluate(container, pace=pace)
        sections.append(md_injection(results["injection"], meta))
    if args.suite == "all" and not container.llm_configured:
        sections.append("_Generation and injection suites skipped: no LLM key configured._")

    text = "\n\n".join(sections)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (out / f"{args.suite}-{args.embedder}-{stamp}.json").write_text(json.dumps(results, indent=2, default=str))
    (out / f"{args.suite}-{args.embedder}-{stamp}.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
