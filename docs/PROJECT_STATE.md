# Project state (read this first when resuming)

**Product:** Verity, an AI support chatbot that answers only from uploaded documents, shows its sources, says "not in your documents" instead of guessing, and hands over to a human when it should.
**Current stage:** Parts 1 and 2 of 3 complete. **Do not start Part 3 until the owner says so.**

## How to resume in a fresh conversation
1. Read this file, then `DECISIONS.md`, then `BUILD_LOG.md`.
2. Run "How to verify" below and confirm everything still passes before changing anything.
3. Keep the architecture. Change it only for a genuine engineering reason, and record it in `DECISIONS.md`.

## What exists
| Area | Implemented |
|---|---|
| **Part 1: RAG core** | Upload PDF/TXT/MD with background indexing, own recursive chunker with page mapping, MiniLM embeddings (`HashEmbedder` for tests only), ChromaDB HNSW cosine index, SQLite as source of truth, history-aware query rewriting, relevance gate with no-LLM abstention, delimited numbered context, SSE streaming, `[n]` citation parsing, Gemini / OpenAI-compatible adapters |
| **Authentication** | Register/login, Argon2id password hashes, short-lived JWT (HS256), role re-read from the DB on every request, `/auth/me`, bootstrap admin from env, optional registration lock |
| **Authorization** | Roles `user` / `agent` / `admin`; admin-only documents, dashboard, user management; agent+admin inbox; conversations owned by their creator (other users get 404) |
| **Intent detection** | Rules for greeting / thanks / "talk to a human" (verb-phrase rules, whole-message social matching) with example-sentence embedding similarity as a backup; default `question` goes to RAG |
| **Escalation** | Triggers: user asks for a human, heuristic frustration score over threshold, 2 consecutive unanswered questions, or the "Talk to a human" button. Escalated conversations: bot goes silent, agent inbox queue, agent replies (customer sees them via polling), resolve, customer writing again returns to the bot |
| **Feedback** | Helpful / Not helpful per answer (one rating per user per message, changeable) |
| **Dashboard** | SQL-aggregated: totals, answered vs not-in-documents, avg generation time, cache hit rate, feedback, messages/day, escalation reasons, intents, top unanswered questions, recent negative feedback, user/role management |
| **Answer cache** | Exact-match, first-turn grounded answers with citations only; key includes knowledge-base content hash + generation config, so uploads/deletes/config changes invalidate automatically; 24 h TTL |
| **Persistence** | Alembic `0001` (Part 1) and `0002` (users, ownership, escalation fields, feedback, cache); tested on a database holding Part 1 data, including downgrade/re-upgrade |
| **Frontend** | React 19 + TypeScript: sign-in/register, streaming chat with citation chips and Evidence panel, feedback buttons, "Talk to a human", escalation banner with polling, Agent inbox, Dashboard, Library, role-aware navigation, responsive layout |
| **Tests** | 127 backend (pytest, ~94% line coverage), 16 frontend (vitest), 35-check live end-to-end script |

## NOT implemented yet (do not claim in interviews)
Evaluation harness and any quality scores (RAGAS or custom), hybrid/BM25 retrieval, reranking, rate limiting and login lockout, refresh tokens / token revocation, password reset and email verification, response/semantic cache beyond exact match, prompt-injection test corpus, Docker/CI/deployment, OCR for scanned PDFs, dark mode, multi-tenant isolation, WebSocket push (agent replies use polling), trained sentiment model (frustration is a heuristic).

## Verified vs not verified (honest account)
**Executed and passing in the build sandbox (Python 3.12, Node 22):**
- `pytest`: 127 passed. Real SQLite, ChromaDB, PyMuPDF, Argon2, JWT and FastAPI app (TestClient). Mutation spot-checks: deliberately breaking cache invalidation, the ownership check and JWT signature verification each made a test fail.
- `npm test`: 16 passed. `npm run build` (tsc + vite build): passes.
- `backend/scripts/e2e_smoke.py` against a live uvicorn: 35/35 checks, including both migrations applied at startup, cache hit, escalation, agent reply, resolve, ownership, feedback, stats. Authenticated streaming through the Vite proxy confirmed unbuffered.

**NOT verified (could not be run in the sandbox):**
- The **real embedding model** and the **real LLM**. Tests use a lexical `HashEmbedder` and a scripted LLM; the smoke run used an extractive stub. Real answer quality, citation behaviour, latency and rate-limit behaviour are unmeasured. The cache timing seen in smoke runs (milliseconds vs ~1 s) reflects the stub's artificial delay, not real LLM latency.
- The **UI in a real browser**: only typecheck, build, unit tests and API/SSE/proxy-level checks. No visual or interaction test was executed, so layout and flows (especially the new inbox, dashboard and polling) may have defects only a browser reveals.
- **Intent and frustration accuracy**: both are rule/threshold based and have no labelled evaluation yet. `INTENT_MIN_SCORE=0.72`, `FRUSTRATION_THRESHOLD=0.6` and `MIN_SCORE=0.30` are uncalibrated.
- Windows-specific behaviour and Python versions other than 3.12.

## How to verify (about 2 minutes)
```
cd backend && python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt && pytest -q
cd ../frontend && npm install && npm test && npm run build
```
Offline end-to-end smoke (no keys or model downloads needed): see the header of `backend/scripts/smoke_server.py`, then run `backend/scripts/e2e_smoke.py`.

## Known limitations
- No rate limiting or lockout: login and chat can be hammered. JWTs cannot be revoked before expiry (deactivating a user does take effect immediately because the user row is checked on every request).
- Access token is in `sessionStorage` (readable by JavaScript if an XSS bug existed).
- Stopping a stream mid-answer does not save the partial assistant message.
- Polling (5 s) means agent replies are not instant; the agent inbox polls every 8 s.
- Frustration detection is a keyword/punctuation heuristic: it misses polite anger and sarcasm and can misfire on quoted text.
- The cache is exact-match on normalized text and only covers first-turn questions.
- Escalated conversations have no SLA, assignment rules or notifications; there is no email.
- Chunking is character-based; PDF tables and columns are flattened; dense-only retrieval can miss exact codes.
- Free-tier Gemini limits are small (a follow-up costs two LLM calls). Check current limits in Google AI Studio.
- Part 1 conversations created before the upgrade have no owner and are not visible to any user (they remain in the database).

## Next (Part 3 direction, NOT started, needs owner approval)
Evaluation harness with real scores and threshold calibration (retrieval, faithfulness, intent and escalation accuracy), hybrid retrieval and/or reranking, security hardening (rate limiting, lockout, prompt-injection corpus), Docker/CI/deployment, final README, architecture diagrams, demo plan and resume text.
