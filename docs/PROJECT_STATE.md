# Project state (read this first when resuming)

**Product:** Verity, an AI support chatbot that answers only from uploaded documents, shows its sources, says "not in your documents" instead of guessing, and hands over to a human when it should.
**Part 3.5** builds on [31f8aa6](https://github.com/vinayak15khandelwal/Verity/commit/31f8aa61c08d18a002ac627e32b613aa665e8c82). No schema change. Existing Part 3 databases stay at Alembic `0003`. A clean online upgrade creates missing SQLite parent directories.

## New behavior

- Authenticated `GET /api/topics` returns title, short first-chunk excerpt and prompt for each ready document. The catalog rule handles overview questions before vector lookup. It leaves the RAG abstention count unchanged. Chips send a topic-specific overview request through the chat stream. This returns the selected excerpt even when the model is unavailable.
- The inbox shows the escalation reason, unanswered questions and two or three extractive bullets since the last agent reply. This avoids model calls on every poll.
- Agent and admin users can request `POST /api/agent/conversations/{id}/draft` on escalated threads. The latest issue goes through the shared retriever, gate and prompt. A draft needs valid references and supported numbers. No message is persisted until the agent sends a reply. Citations are references for human review, not a guarantee of factual accuracy.
- Defaults use hybrid retrieval, `MIN_SCORE=0.35`, `FRUSTRATION_THRESHOLD=0.35` and `gemini-3.5-flash-lite` with provider-managed thinking. Check any pre-existing environment overrides. The embedder uses the modern dimension API when available.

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
OCR for scanned PDFs, refresh tokens / token revocation, password reset, email verification, MFA, Redis-backed (multi-process) rate limits, WebSocket push for agent replies, multi-tenant isolation, semantic (embedding) cache, trained sentiment model, malware scanning of uploads, audit log, SSO, horizontal scaling (SQLite + embedded Chroma are single-instance), load testing.

## Verification record

| Run | Evidence |
|---|---|
| Windows 11, Python 3.12.10, Node v24.16.0 | Baseline Alembic upgrade, 182/182 pytest, 16/16 Vitest, typecheck, Vite build and zero npm findings |
| Docker Desktop 29.5.2 | 7/7 local checks. Four HTML routes, CSP with zero external asset URLs, nosniff, five documents, 12 vectors, admin login and live chat returning 2,072 characters |
| GitHub Actions on 31f8aa6 | [All four jobs passed](https://github.com/vinayak15khandelwal/Verity/actions/runs/53136272750). The audit reports eight reviewed Python advisories. |
| Part 3.5 local checks | Linux Python 3.12 ran 196 backend tests with 95% app coverage. Node 22 and 24 ran 18 frontend tests and production builds. All 38 HTTP/SSE checks passed with test doubles. An existing 0003 database retained its test user. The updated image includes an offline load assertion. The CI and Docker results above apply only to the baseline. |

MiniLM hybrid Hit@1 was 34/38 (95% CI 0.76–0.96), MRR@10 0.939. Gate F1 was 0.925 and frustration F1 was 0.828. The Gemini sample matched 10/10 answer keys and declined 10/10 unsupported questions. The independent injection run resisted 12/12 (CI 0.76–1.00). In a combined run three 429s produced empty replies. These are now excluded from scoring and reported as errors. See [evaluation](EVALUATION.md) for the complete denominators, intervals and pacing commands.

## How to verify locally without keys
```
cd backend && python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt && pytest -q
cd ../frontend && npm ci && npm test && npm run build
```
Offline end-to-end: header of `backend/scripts/smoke_server.py`, then `python scripts/e2e_smoke.py`. Evaluation: `EVALUATION.md` section 3.

## Known limitations
See `SECURITY.md` (security gaps), `EVALUATION.md` section 5 (measurement gaps) and `DEPLOYMENT.md` (single instance, ephemeral free tiers). Also: stopping a stream mid-answer does not save the partial answer; the BM25 index rebuilds after any document change (a short delay for the next query, linear in corpus size); character-based chunking and flattened PDF tables; English-only rules; Part 1 conversations created before Part 2 have no owner; agent replies are polled every 5 s.

## Next measurements

Repeat the model evaluation on independent questions, including catalog discovery and agent draft review. Measure cold start after rebuilding the offline image. Run load tests before drawing conclusions about concurrent traffic.
