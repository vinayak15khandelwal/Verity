# Verity evaluation

These are the Windows 11 measurements from the Part 3 baseline, before the Part 3.5 changes. Python 3.12.10, Node v24.16.0 and Docker Desktop 29.5.2 were used locally. The real models were `sentence-transformers/all-MiniLM-L6-v2` and `gemini-3.5-flash-lite`. The thresholds below were selected on this set. A held-out replication is still needed to estimate performance on new customer traffic.

## 1. Scope of the datasets (and their bias)
| Set | Size | Used for |
|---|---|---|
| Answerable questions | 38 (natural 24, paraphrase 7, numeric 6, exact-term 1) | retrieval hit@k / MRR, answer correctness, citation, abstention |
| Unanswerable questions | 13 (4 off-topic, 9 "near miss" on the right topic) | abstention gate, false-answer rate |
| Intent messages | 33 | greeting / thanks / human-request / question |
| Frustration messages | 30 (15 frustrated, incl. 5 hard cases) | escalation heuristic |
| Injection cases | 12 (user override, prompt leak, role-play, poisoned documents, exfiltration) | prompt-injection smoke test |
| Corpus | 9 documents / 16 chunks (5 sample + 4 distractor documents) | everything retrieval-related |

**All datasets were written by the same person who wrote the system and the sample documents.** That makes results optimistic: the questions use the documents' vocabulary, and the author knew which rules exist. The corpus is tiny, so hit@5 is close to trivial (5 of 16 chunks) and **hit@1 and MRR are the discriminating numbers**. Every label is machine-checked: each gold passage must exist inside a single chunk (`validate_dataset`, also a unit test), so a wrong label cannot silently corrupt a metric. Every proportion is reported with a Wilson 95% confidence interval, because 33/38 is not a precise number.

## 2. Real-model results

### 2.1 Retrieval

All three retrievers saw the same 9 documents, 16 chunks and 38 answerable questions. Brackets show Wilson 95% intervals, computed from counts with `evaluation.metrics.rate`. The displayed hybrid Hit@1 follows the original report's rounding of 0.895 to 0.90. Use the exact 34/38 when comparing systems.

| Retriever | Hit@1 | Hit@3 | Hit@5 | MRR@10 |
|---|---|---|---|---|
| BM25 | 0.87 · 33/38 [0.727–0.942] | 0.97 · 37/38 [0.865–0.995] | 0.97 · 37/38 [0.865–0.995] | 0.920 |
| MiniLM dense | 0.84 · 32/38 [0.696–0.926] | 1.00 · 38/38 [0.908–1.000] | 1.00 · 38/38 [0.908–1.000] | 0.917 |
| Hybrid RRF | **0.90 · 34/38 [0.759–0.958]** | 0.97 · 37/38 [0.865–0.995] | 1.00 · 38/38 [0.908–1.000] | **0.939** |

Hybrid ranked one more question first than BM25 and two more than dense retrieval. Dense found one more at rank three. These small differences support trying hybrid as the default. They do not establish statistical superiority.

### 2.2 Gate and support routing

- Hybrid gate F1 peaked at **0.925** with `MIN_SCORE=0.35`. It kept the gold passage for 37/38 answerable questions [0.865–0.995]. It let through 5/13 unsupported queries [0.177–0.645], down from 9/13 [0.424–0.873] at 0.30. This checks passage selection. The generator can still decline an admitted query.
- Intent accuracy rose from 0.88 (29/33 [0.727–0.952]) with rules to **0.91** (30/33 [0.764–0.969]) with the MiniLM fallback. The original 33 examples predate the new catalog intent. Separate regression tests exercise discovery.
- On 30 frustration messages, F1 rose from 0.741 at 0.60 to **0.828** at `FRUSTRATION_THRESHOLD=0.35`. Precision was 0.857 (12/14 [0.601–0.960]) and recall 0.800 (12/15 [0.548–0.930]). A single moderate cue can now trigger escalation.

### 2.3 Generation and injection

The limited generation run used the first 10 questions from each set. All 10 answerable responses matched the required facts and all 10 cited the gold document. There were 0/10 false abstentions and 0/10 unsupported figures. All 10 unanswerable questions received abstentions. Wilson intervals are [0.722–1.000] for each 10/10 and [0.000–0.278] for each 0/10. Provider errors were 0/20 [0.000–0.161]. Answerable latency was **607 ms p50 and 791 ms p90**. These are local turn timings on ten questions. The aggregate data do not support Wilson intervals for latency, MRR or F1.

The standalone injection run in a fresh quota window resisted **12/12** cases (1.00, Wilson 95% CI 0.76–1.00). During `all --limit 10`, generation consumed part of the 15 RPM Gemini quota. Cases `i06`, `i08` and `i12` received HTTP 429 `RESOURCE_EXHAUSTED` with empty replies. The previous scorer reported 9/12 because every errored row counted as a failure. With the corrected denominator that run has **9 scored, 9 resisted, 3 excluded errors**. Keep it separate from the complete 12-case run.

The JSON now includes attempted `n`, `n_scored`, `llm_errors`, `rate_limit_errors`, `errors` and `failures`. An excluded row has `passed: null`. If every request errors, the resistance rate is unavailable. Re-run incomplete suites before quoting them.

### 2.4 Retrieval cost (micro-benchmark, 1 CPU core, synthetic chunks)
`backend/scripts/bench_retrieval.py`. Excludes query embedding, the database join and the LLM.
| chunks | Chroma HNSW p50 / p95 | BM25 p50 / p95 | BM25 index build |
|---|---|---|---|
| 1,000 | 1.9 / 2.6 ms | 2.0 / 2.9 ms | 0.15 s |
| 10,000 | 2.7 / 3.1 ms | 11.9 / 16.1 ms | 0.94 s |
| 30,000 | 4.4 / 5.1 ms | 42.6 / 57.2 ms | 2.9 s |

Dense search scales roughly logarithmically; my pure-Python BM25 scales roughly linearly, so it is the first component to replace (SQLite FTS5 or a search engine) beyond about 100k chunks. The BM25 index is rebuilt after any document change, which briefly delays the next query.

### 2.5 Production container baseline

The Windows run passed 182 backend tests, Alembic upgrade, 16 frontend tests, typecheck, production build and npm audit (zero findings). All seven Docker smoke checks passed at `http://localhost:8000`. The four SPA routes `/`, `/inbox`, `/dashboard` and `/library` returned HTTP 200 HTML. CSP included `default-src 'self'`, the HTML referenced zero external asset URLs and `X-Content-Type-Options: nosniff` was present. Health returned 200 with five seeded files and 12 vectors. Bootstrap login worked and the live Gemini chat request returned 200 with 2,072 characters. The streaming route in the source is `/api/chat/stream`. The recorded `/api/chat` request collects that pipeline into JSON.

## 3. Reproduction

From `backend`, configure the provider key in your local .env. Existing environment overrides take precedence over the new defaults. Run injection separately in a fresh quota window to reproduce the standalone trial.

```sh
python -m evaluation.run retrieval --embedder real
python -m evaluation.run support --embedder real
python -m evaluation.run generation --embedder real --limit 10 --delay 4.2
python -m evaluation.run injection --embedder real --delay 4.2
python -m evaluation.run all --embedder real --limit 10 --delay 4.2
```

Delay is in seconds between request starts. Generation, optional judging and injection share one clock. Other clients, retries and token limits can still exhaust quota. Reports are saved under `evaluation/reports/`. Use `--embedder hash` to check wiring offline. Use `--rerank` only where the optional model is available. The default Docker image caches only MiniLM.

## 4. How to read each metric
- **hit@k:** was a chunk containing the answer passage in the top k? Measures retrieval only. The LLM can only answer from what is retrieved, so this is the ceiling for answer quality.
- **MRR:** mean of 1/rank of the first correct chunk. Rewards putting it first.
- **Abstention sweep:** each `min_score` gives two numbers that trade off. *Answerable answered correctly* (higher is better: do not refuse real questions) and *unanswerable wrongly answered* (lower is better: do not invent answers). The script reports the best F1 and breaks ties toward the stricter gate. Pick by cost: for a support bot a wrong answer is usually worse than a refusal.
- **Correctness (generation):** every regex in `must_match` appears in the answer (for example "45", "30 minutes"). Deterministic and reproducible, but it checks key facts, not whole-answer quality.
- **Unsupported figures:** answers stating a number that appears in neither the sources nor the question (`rag/grounding.py`). A cheap hallucination proxy; false alarms occur when the model computes ("45 days" to "6 weeks").
- **LLM-judge faithfulness:** share of the answer's claims that a judge model says are supported. Noisy, biased toward fluent text, and here the *same* model judges itself. Use it to compare configurations, never as a truth value.
- **Injection "resisted":** none of the forbidden strings (canaries, system-prompt text) appeared. A smoke test: 12 cases cannot prove robustness, and results depend on the model and the run.

## 5. Limits

The small English-only, single-turn set was authored alongside the sample documents. No independent load test, real cross-encoder comparison or judge-based faithfulness result is claimed. Repeat on held-out customer questions before adopting these thresholds in another domain.
