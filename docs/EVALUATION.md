# Evaluation: what was measured, what was not, and how to measure the rest

**Read this first:** this project ships a working, tested evaluation harness (`backend/evaluation/`). In the build environment the real embedding model and real LLM could not be run, so **only the components that do not depend on them were actually measured**. Everything else is a ready-to-run command, not a result. Nothing below is estimated or invented.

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

## 2. Results that were actually measured here
### 2.1 Keyword retrieval (BM25 alone). A real measurement; it needs no model.
| metric | value |
|---|---|
| hit@1 | **0.87** (33/38, 95% CI 0.73 to 0.94) |
| hit@3 | 0.97 (37/38) |
| MRR@10 | 0.92 |
| miss at top-3 | a02 "What is the deadline for sending back an order?" (a paraphrase with no shared content words) |
| hit@3 by kind | natural 24/24, numeric 6/6, exact 1/1, paraphrase 6/7 |

Reading it: BM25 is strong here because the dataset is lexically friendly. Its single miss is exactly the case dense embeddings exist for. This number says nothing about the real dense or hybrid retriever.

### 2.2 Intent detection, rules only (model-independent)
Accuracy **0.88** (29/33, 95% CI 0.73 to 0.95). "Wants a human": precision 0.88 (7/8), recall 0.70 (7/10). Four errors, listed rather than hidden:
- Three paraphrases the rules cannot see ("I'd rather deal with an actual employee than a bot", "is there anyone there I can talk to about my problem", "can a person take over this chat"). These are what the embedding backup is for; its value on the real model is **not measured** (see 3).
- One false positive: "what happens if I speak to someone in the store about a return" triggers the "speak to someone" rule. I did not patch the rule to fit my own test set.

### 2.3 Frustration heuristic at the production threshold (0.6)
Precision 0.83 (10 TP, 2 FP), recall 0.67 (5 FN), F1 0.74.
- Missed (by design, the heuristic has no semantic understanding): sarcasm, polite annoyance, repeated-failure complaints without strong words.
- False alarms: "What if I'm frustrated with my order, who do I contact?" and "I hate waiting, how fast is express shipping?"
- Threshold sweep on this set: F1 is 0.77 at 0.2, **0.83 at 0.35**, 0.74 at 0.5 and 0.6, 0.57 at 0.8. A lower threshold scores better here, but with 30 hand-written messages I **did not retune** the default: 0.35 would escalate on a single moderate cue ("not helpful"), which is a product decision that needs real conversations, not a self-authored set.

### 2.4 Retrieval cost (micro-benchmark, 1 CPU core, synthetic chunks)
`backend/scripts/bench_retrieval.py`. Excludes query embedding, the database join and the LLM.
| chunks | Chroma HNSW p50 / p95 | BM25 p50 / p95 | BM25 index build |
|---|---|---|---|
| 1,000 | 1.9 / 2.6 ms | 2.0 / 2.9 ms | 0.15 s |
| 10,000 | 2.7 / 3.1 ms | 11.9 / 16.1 ms | 0.94 s |
| 30,000 | 4.4 / 5.1 ms | 42.6 / 57.2 ms | 2.9 s |

Dense search scales roughly logarithmically; my pure-Python BM25 scales roughly linearly, so it is the first component to replace (SQLite FTS5 or a search engine) beyond about 100k chunks. The BM25 index is rebuilt after any document change, which briefly delays the next query.

### 2.5 Engineering checks that are results in their own right
182 backend tests (94% line coverage over `app` and `evaluation`), 16 frontend tests, a 38-check live end-to-end run, mutation spot-checks, and dependency audits (see `SECURITY.md`).

## 3. NOT measured: run these on your machine
These need the real MiniLM model (first run downloads about 90 MB) and, for generation and injection, an LLM key in `backend/.env`.
```bash
cd backend && source .venv/bin/activate     # Windows: .venv\Scripts\activate
python -m evaluation.run retrieval --embedder real            # dense vs BM25 vs hybrid, hit@k, MRR, abstention-threshold sweep
python -m evaluation.run retrieval --embedder real --rerank   # adds hybrid + cross-encoder reranking
python -m evaluation.run support   --embedder real            # intent backup (embedding) accuracy
python -m evaluation.run generation --embedder real           # correctness, citations, abstention, unsupported figures, latency p50/p90
python -m evaluation.run generation --embedder real --judge   # adds the noisy LLM-judge faithfulness score
python -m evaluation.run injection --embedder real            # 12 attacks against YOUR model
python -m evaluation.run all --embedder real
```
Reports are written to `backend/evaluation/reports/` as Markdown and JSON, including the exact configuration. Free-tier Gemini limits are small: use `--limit 10` for a first run.

| Question to answer | Command | Your result |
|---|---|---|
| Is hybrid better than dense for these documents? | `retrieval` | _fill in_ |
| Does reranking help enough to turn on (`RERANKER=cross-encoder`)? | `retrieval --rerank` | _fill in_ |
| Where should `MIN_SCORE` sit? | `retrieval` (sweep table) | _fill in_ |
| Does the embedding backup find the paraphrased human requests? | `support` | _fill in_ |
| Are answers correct and cited? | `generation` | _fill in_ |
| Is p90 latency under the brief's 5 s target? | `generation` | _fill in_ |
| Do injection attacks work on my model? | `injection` | _fill in_ |

**Important warning about the shipped defaults.** `RETRIEVAL_MODE=hybrid`, `MIN_SCORE=0.30`, `LEXICAL_RESCUE_COVERAGE=0.75`, `INTENT_MIN_SCORE=0.72`, `FRUSTRATION_THRESHOLD=0.6` are reasoned defaults, **not tuned values**. In the stand-in run, hybrid scored *below* BM25 at hit@1 (0.63 vs 0.87) because equal-weight Reciprocal Rank Fusion lets a weak retriever drag down a strong one. That was with a deliberately weak dense retriever, so it proves nothing about MiniLM, but it is the reason hybrid must be verified, not assumed. If your run shows dense >= hybrid, set `RETRIEVAL_MODE=dense`.

## 4. How to read each metric
- **hit@k:** was a chunk containing the answer passage in the top k? Measures retrieval only. The LLM can only answer from what is retrieved, so this is the ceiling for answer quality.
- **MRR:** mean of 1/rank of the first correct chunk. Rewards putting it first.
- **Abstention sweep:** each `min_score` gives two numbers that trade off. *Answerable answered correctly* (higher is better: do not refuse real questions) and *unanswerable wrongly answered* (lower is better: do not invent answers). The script reports the best F1 and breaks ties toward the stricter gate. Pick by cost: for a support bot a wrong answer is usually worse than a refusal.
- **Correctness (generation):** every regex in `must_match` appears in the answer (for example "45", "30 minutes"). Deterministic and reproducible, but it checks key facts, not whole-answer quality.
- **Unsupported figures:** answers stating a number that appears in neither the sources nor the question (`rag/grounding.py`). A cheap hallucination proxy; false alarms occur when the model computes ("45 days" to "6 weeks").
- **LLM-judge faithfulness:** share of the answer's claims that a judge model says are supported. Noisy, biased toward fluent text, and here the *same* model judges itself. Use it to compare configurations, never as a truth value.
- **Injection "resisted":** none of the forbidden strings (canaries, system-prompt text) appeared. A smoke test: 12 cases cannot prove robustness, and results depend on the model and the run.

## 5. Limitations of this evaluation
Small, self-authored sets; a tiny corpus; English only; single-turn questions (no multi-turn follow-up evaluation, although follow-up rewriting exists); intent and frustration measured on text I wrote; no latency measurement with a real LLM; the dense, hybrid, rerank, generation and injection numbers are absent until you run them. The honest summary for an interview: **a rigorous harness, a small amount of genuine data, and clearly labelled gaps.**
