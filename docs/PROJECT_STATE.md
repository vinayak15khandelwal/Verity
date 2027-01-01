# Project state (read this first when resuming)

**Product:** Verity, an AI support chatbot that answers only from uploaded documents, shows its sources, says "not in your documents" instead of guessing, and hands over to a human when it should.
**Current stage:** All three parts are built (this is the final snapshot). Further work is optional; see "If you continue".

## How to resume in a fresh conversation
1. Read this file, then `DECISIONS.md`, `EVALUATION.md` and `BUILD_LOG.md`.
2. Run "How to verify" below and confirm everything passes before changing anything.
3. Keep the architecture; record any change in `DECISIONS.md`.

## What exists
| Area | Implemented |
|---|---|
| **RAG core (Part 1)** | PDF/TXT/MD upload with background indexing; own overlap-aware chunker with page mapping; MiniLM embeddings (lexical `HashEmbedder` for tests only); ChromaDB HNSW cosine index with SQLite as source of truth; history-aware query rewriting; relevance gate with no-LLM abstention; delimited numbered context; SSE streaming; `[n]` citations; Gemini / OpenAI-compatible adapters |
| **Accounts and workflow (Part 2)** | Argon2id + JWT auth, roles user/agent/admin, owner-scoped conversations; intent detection (rules + embedding backup); heuristic frustration score; escalation (asked for a human / frustration / two unanswered / button) into an agent inbox with reply and resolve; helpful/not-helpful feedback; admin dashboard from real data; exact-match answer cache that self-invalidates |
| **Advanced AI (Part 3)** | Hybrid retrieval: from-scratch BM25 + dense fused with Reciprocal Rank Fusion (deterministic tie-breaks), keyword-evidence rescue for the relevance gate, optional cross-encoder reranker (off by default); deterministic unsupported-numbers check shown as a caution and counted on the dashboard; per-stage timings |
| **Security (Part 3)** | Sliding-window rate limits (chat, auth, upload) with `Retry-After`; per-(email, IP) login lockout; proxy-header trust switch; security headers incl. CSP/HSTS (pure ASGI); PDF page cap; production refuses to start without a strong `JWT_SECRET`; dependency audits triaged (`SECURITY.md`) |
| **Evaluation (Part 3)** | `backend/evaluation/`: 5 labelled datasets (machine-validated gold passages), metrics with Wilson CIs, retrieval / abstention-sweep / intent / frustration / generation / injection suites, LLM-judge option, CLI that writes Markdown+JSON reports and flags stand-in runs |
| **Delivery (Part 3)** | Single-container Dockerfile (serves the built SPA), docker-compose, GitHub Actions workflow, demo-document seeding, SPA serving with traversal protection, deployment guide, demo plan, resume text |
| **Migrations** | Alembic `0001` (core), `0002` (auth, escalation, feedback, cache), `0003` (grounding flags); tested on data from earlier versions |
| **Frontend** | React 19 + TypeScript: sign-in, streaming chat, citation chips and Evidence panel, feedback, "Talk to a human", unverified-figures caution, agent inbox, dashboard, library, role-aware navigation, responsive layout |

## NOT implemented (do not claim in interviews)
OCR for scanned PDFs, refresh tokens / token revocation, password reset, email verification, MFA, Redis-backed (multi-process) rate limits, WebSocket push for agent replies, multi-tenant isolation, semantic (embedding) cache, trained sentiment model, malware scanning of uploads, audit log, SSO, horizontal scaling (SQLite + embedded Chroma are single-instance), load testing, any real-model evaluation results (see below).

## Verified vs not verified (honest account)
**Executed and passing in the build sandbox (Python 3.12, Node 22, 1 CPU core):**
- `pytest`: **182 passed**, 94% line coverage over `app` and `evaluation`. Real SQLite, ChromaDB, PyMuPDF, Argon2, JWT, FastAPI (TestClient).
- `npm test`: **16 passed**; `npm run build` (tsc + vite): passes; `npm audit`: 0 vulnerabilities.
- Live end-to-end script against uvicorn: **38/38** checks (all three migrations at startup, ownership, escalation + agent reply, cache, feedback, stats, lockout with `Retry-After`, security headers, stage timings). Authenticated streaming through the Vite proxy is unbuffered.
- Production-mode single process (built SPA, seeding, headers, deep links, traversal, refuse-to-start without secret) verified with curl.
- Mutation spot-checks on 9 controls (cache key, ownership, JWT signature, rate limiter, lockout reset, SPA confinement, headers, grounding, keyword fusion); one survivor led to a new test; a flaky test exposed a real nondeterministic tie-break, now fixed.
- Evaluation harness itself (labels validated, metrics, checkers incl. a vulnerable-model double that the injection checker correctly fails).
- Genuine measurements: BM25 retrieval, rule-based intent detection, frustration heuristic, retrieval micro-benchmark (`EVALUATION.md` section 2).

**NOT verified (could not be run in the sandbox):**
- The **real embedding model** (MiniLM), the **real LLM** (Gemini/OpenAI), the **cross-encoder**. Dense, hybrid, rerank, generation, faithfulness and injection results do not exist yet: run `python -m evaluation.run all --embedder real`.
- The **Docker image build** (no Docker daemon) and the **CI workflow** (YAML parses; never executed).
- The **UI and the Content-Security-Policy in a real browser**: no visual or interaction test was run.
- Windows and Python versions other than 3.12.
- Behaviour under load, with multiple workers, or on a real hosting platform.
- All defaults that depend on those models (`RETRIEVAL_MODE=hybrid`, `MIN_SCORE`, `LEXICAL_RESCUE_COVERAGE`, `INTENT_MIN_SCORE`, `FRUSTRATION_THRESHOLD`) are **unmeasured, uncalibrated defaults**.

## How to verify (about 2 minutes, no keys needed)
```
cd backend && python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt && pytest -q
cd ../frontend && npm install && npm test && npm run build
```
Offline end-to-end: header of `backend/scripts/smoke_server.py`, then `python scripts/e2e_smoke.py`. Evaluation: `EVALUATION.md` section 3.

## Known limitations
See `SECURITY.md` (security gaps), `EVALUATION.md` section 5 (measurement gaps) and `DEPLOYMENT.md` (single instance, ephemeral free tiers). Also: stopping a stream mid-answer does not save the partial answer; the BM25 index rebuilds after any document change (a short delay for the next query, linear in corpus size); character-based chunking and flattened PDF tables; English-only rules; Part 1 conversations created before Part 2 have no owner; agent replies are polled every 5 s.

## If you continue (suggestions, not started)
1. Run the real evaluation and set the defaults from your own results; add 100+ real, independently written questions.
2. Build and run the Docker image; deploy a demo; verify the UI and CSP in a browser, including keyboard and mobile.
3. Move rate limits to Redis and the keyword index to SQLite FTS5 if you need more than one instance or more than ~100k chunks.
4. Add refresh tokens, password reset and an audit log before any real users.
