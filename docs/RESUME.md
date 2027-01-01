# Resume and profile text

Everything below describes features that **exist in the codebase** (all three parts are built). Numbers appear only where they are engineering facts produced during the build. Bracketed lines `[...]` need a measurement from **your own run** of the evaluation harness before you use them. Delete anything you are not ready to defend: an interviewer can open the repository and ask about any line.

## Title line
**Verity: Document-Grounded AI Support Chatbot (RAG)** | Python, FastAPI, React, TypeScript, ChromaDB, sentence-transformers, SQLAlchemy, Docker
*GitHub: [link]*

## Version A: 4 bullets, all roles (recommended)
- Built a full-stack RAG support chatbot that answers only from uploaded PDF/TXT/Markdown documents: streamed replies, inline citations linked to the exact source passage and page, an explicit "not in your documents" fallback, multi-turn memory with history-aware query rewriting, and a deterministic check that flags answers stating figures absent from their sources.
- Engineered the retrieval pipeline end to end: a custom overlap-aware chunker, MiniLM embeddings with an HNSW cosine index in ChromaDB, a from-scratch BM25 index fused with dense search via Reciprocal Rank Fusion, an optional cross-encoder reranker, and layered prompt-injection mitigation.
- Delivered the support workflow and production layer: JWT authentication with role-based access (customer, agent, admin), intent detection and frustration-based escalation into an agent inbox, answer feedback, an analytics dashboard computed from real conversations, a cache that self-invalidates when the knowledge base changes, rate limiting, login lockout and security headers.
- Built an evaluation and test harness rather than trusting demos: labelled retrieval, abstention, intent, frustration and prompt-injection datasets with confidence intervals and threshold sweeps, 180+ automated tests with mutation spot-checks, a live end-to-end suite, a CI workflow, and a single-container Docker deployment.

## Version B: AI / ML / GenAI roles (5 bullets)
- Designed a grounded RAG system with a two-layer abstention strategy (a relevance gate that skips the LLM entirely, plus an in-prompt refusal sentinel) and a deterministic numeric-grounding check as a hallucination proxy.
- Implemented hybrid retrieval: dense MiniLM/Chroma search and a custom BM25 index combined with Reciprocal Rank Fusion, with a keyword-evidence rescue for exact-term queries and an optional cross-encoder reranking stage.
- Built an evaluation harness covering retrieval (hit@k, MRR), abstention-threshold calibration, intent and escalation accuracy, answer correctness, citation accuracy, LLM-judge faithfulness and a 12-case prompt-injection suite; reported with Wilson confidence intervals and a stand-in embedder clearly labelled so no result is overstated.
- Added history-aware query rewriting, intent classification (rules plus embedding similarity) and a heuristic frustration score that routes conversations to human agents.
- [Optional, only after running `python -m evaluation.run retrieval --embedder real`: "Compared dense, BM25 and hybrid retrieval on a [N]-question labelled set and selected [configuration] (hit@1 [X] vs [Y])."]
- [Optional, only after `generation`: "Measured answer correctness [X]% and citation accuracy [Y]% on [N] questions with a [model] backend."]

## Version C: SDE / full-stack roles (5 bullets)
- Built a React + TypeScript frontend and FastAPI backend with Server-Sent-Events streaming, a persistent evidence panel, a role-aware shell (chat, agent inbox, admin dashboard, document library) and a responsive layout.
- Designed the data layer with SQLAlchemy 2 and three versioned Alembic migrations (tested against a database holding earlier data, including downgrade and re-upgrade); background document ingestion with status tracking, deduplication and cleanup of partial writes.
- Implemented authentication and authorization: Argon2id password hashing, short-lived JWTs with the role re-read per request, owner-scoped resources, rate limiting with `Retry-After`, per-(email, IP) login lockout, CSP and security headers, and upload hardening; audited dependencies and triaged the advisories.
- Wrote 180+ backend and 16 frontend tests (about 94% backend line coverage) plus a live end-to-end suite; used mutation spot-checks, which exposed a weak test and a nondeterministic ranking tie-break that were then fixed.
- Containerised the app as a single multi-stage Docker image that also serves the built SPA, with a docker-compose file and a GitHub Actions pipeline (tests, typecheck, build, audit). [Add only after you have run `docker compose up` successfully.]

## One-paragraph summary (LinkedIn "Projects" or a portfolio)
Verity is a support chatbot that answers customer questions only from documents you upload. It retrieves passages with hybrid dense and keyword search, streams a cited answer with the exact evidence shown beside it, and says "not in your documents" instead of guessing. Customers can ask for a human at any time, or are handed over when they seem frustrated or the bot fails twice; agents reply from an inbox, and admins see a dashboard of unanswered questions and feedback. I built the whole stack (FastAPI, React and TypeScript, ChromaDB, SQLAlchemy) together with an evaluation harness, security hardening, and tests.

## 30-second interview pitch
"Support chatbots invent policies. Verity retrieves passages from the customer's own documents, makes the model answer only from them, shows the cited passage, and refuses when it can't find an answer. If the customer is stuck or upset it hands over to a human agent. I built it end to end and also built an evaluation harness, because I wanted to say what is measured and what isn't."

## What NOT to claim
- Any accuracy, hit-rate, latency, "% fewer hallucinations" or cost figure that you did not produce with `python -m evaluation.run` on your machine. The numbers in `EVALUATION.md` are partial and mostly from rule-based components or a stand-in embedder.
- "Production-ready", "deployed" or "scalable": it is a single-instance system (SQLite plus embedded Chroma) and the Docker image and CI were not built or run in the authoring environment.
- Reranking, hybrid retrieval or the escalation rules "improving" anything, until your own run shows it.
- Prompt-injection "protection": say "mitigation, with a test harness"; resilience against your model is unmeasured until you run it.
- Anything from the Parts 1-3 "not built" lists in `PROJECT_STATE.md` (OCR, refresh tokens, MFA, Redis-backed limits, WebSocket push, multi-tenancy).

## ATS keywords (use only those that apply)
RAG, retrieval-augmented generation, LLM, embeddings, vector database, hybrid search, BM25, reranking, semantic search, prompt engineering, prompt injection, evaluation, FastAPI, REST API, SSE streaming, React, TypeScript, SQLAlchemy, Alembic, ChromaDB, JWT, RBAC, Docker, CI/CD, pytest, GitHub Actions.
