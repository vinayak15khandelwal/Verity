# Resume and profile text

## Recommended two bullets

- Built a document-grounded support assistant with FastAPI, React, MiniLM and ChromaDB. Combined dense search and BM25 with Reciprocal Rank Fusion, ranking the correct passage first for **34/38** labelled questions with **0.939 MRR@10**.
- Implemented cited streaming answers, role-based handoffs and editable agent drafts. Tuned the relevance gate to retain **37/38** gold passages while reducing unsupported queries admitted from **9/13 to 5/13**.

## Evidence for follow-up questions

The [local evaluation](EVALUATION.md) used nine documents and 16 chunks. Hybrid Hit@1 had a Wilson 95% CI of 0.76–0.96. With `gemini-3.5-flash-lite`, 10/10 answers matched the key facts and cited the gold document. All 10 unsupported questions received abstentions (each 10/10 interval 0.72–1.00). Answerable p50/p90 was 607/791 ms. The Windows production container passed seven smoke checks including CSP, deep links, login and Gemini chat. The standalone injection trial resisted 12/12 cases (CI 0.76–1.00). Three 429s in a different run exposed a scoring bug, now covered by regression tests.

## Title line
**Verity: Document-Grounded AI Support Chatbot (RAG)** | Python, FastAPI, React, TypeScript, ChromaDB, sentence-transformers, SQLAlchemy, Docker
[GitHub](https://github.com/vinayak15khandelwal/Verity)

## Version A: 4 bullets, all roles (recommended)
- Built a full-stack RAG support chatbot that answers only from uploaded PDF/TXT/Markdown documents: streamed replies, inline citations linked to the exact source passage and page, an explicit "not in your documents" fallback, multi-turn memory with history-aware query rewriting, and a deterministic check that flags answers stating figures absent from their sources.
- Engineered the retrieval pipeline end to end: a custom overlap-aware chunker, MiniLM embeddings with an HNSW cosine index in ChromaDB, a from-scratch BM25 index fused with dense search via Reciprocal Rank Fusion, an optional cross-encoder reranker, and layered prompt-injection mitigation.
- Delivered the support workflow and production layer: JWT authentication with role-based access (customer, agent, admin), intent detection and frustration-based escalation into an agent inbox, answer feedback, an analytics dashboard computed from real conversations, a cache that self-invalidates when the knowledge base changes, rate limiting, login lockout and security headers.
- Built a labelled evaluation harness with threshold sweeps, confidence intervals and a separate provider-error count for the injection suite.

## Version B: AI / ML / GenAI roles (5 bullets)
- Designed a grounded RAG system with a two-layer abstention strategy (a relevance gate that skips the LLM entirely, plus an in-prompt refusal sentinel) and a deterministic numeric-grounding check as a hallucination proxy.
- Implemented hybrid retrieval: dense MiniLM/Chroma search and a custom BM25 index combined with Reciprocal Rank Fusion, with a keyword-evidence rescue for exact-term queries and an optional cross-encoder reranking stage.
- Built an evaluation harness covering retrieval (hit@k, MRR), abstention-threshold calibration, intent and escalation accuracy, answer correctness, citation accuracy, LLM-judge faithfulness and a 12-case prompt-injection suite; reported with Wilson confidence intervals and a stand-in embedder clearly labelled so no result is overstated.
- Added history-aware query rewriting, intent classification (rules plus embedding similarity) and a heuristic frustration score that routes conversations to human agents.
- Compared MiniLM dense, BM25 and hybrid retrieval on 38 labelled questions. Hybrid MRR@10 reached 0.939 versus 0.917 dense and 0.920 BM25.


## Version C: SDE / full-stack roles (5 bullets)
- Built a React + TypeScript frontend and FastAPI backend with Server-Sent-Events streaming, a persistent evidence panel, a role-aware shell (chat, agent inbox, admin dashboard, document library) and a responsive layout.
- Designed the data layer with SQLAlchemy 2 and three versioned Alembic migrations (tested against a database holding earlier data, including downgrade and re-upgrade); background document ingestion with status tracking, deduplication and cleanup of partial writes.
- Implemented authentication and authorization: Argon2id password hashing, short-lived JWTs with the role re-read per request, owner-scoped resources, rate limiting with `Retry-After`, per-(email, IP) login lockout, CSP and security headers, and upload hardening; audited dependencies and triaged the advisories.
- Tested the core pipeline with 196 pytest cases, 18 Vitest cases and 38 HTTP/SSE checks, including ownership, rate limits and support workflows.
- Containerised the React and FastAPI application with a multi-stage Docker build and verified the baseline on Windows and GitHub Actions.

## One-paragraph summary (LinkedIn "Projects" or a portfolio)
Verity is a support chatbot that answers customer questions only from documents you upload. It retrieves passages with hybrid dense and keyword search, streams a cited answer with the exact evidence shown beside it, and says "not in your documents" instead of guessing. Customers can ask for a human at any time, or are handed over when they seem frustrated or the bot fails twice; agents reply from an inbox, and admins see a dashboard of unanswered questions and feedback. I built the whole stack (FastAPI, React and TypeScript, ChromaDB, SQLAlchemy) together with an evaluation harness, security hardening, and tests.

## 30-second interview pitch
"Support chatbots invent policies. Verity retrieves passages from the customer's own documents, makes the model answer only from them, shows the cited passage, and refuses when it can't find an answer. If the customer is stuck or upset it hands over to a human agent. I built it end to end and also built an evaluation harness, because I wanted to say what is measured and what isn't."

## What NOT to claim
- The benchmark is small and self-authored. Report sample sizes and avoid extrapolating to all users.
- Local Docker verification does not establish hosted availability or horizontal scalability.
- Reranking gains and reductions in hallucination rates have no measured baseline.
- The injection suite covers twelve cases. It cannot establish comprehensive protection.
- Anything from the Parts 1-3 "not built" lists in `PROJECT_STATE.md` (OCR, refresh tokens, MFA, Redis-backed limits, WebSocket push, multi-tenancy).

## ATS keywords (use only those that apply)
RAG, retrieval-augmented generation, LLM, embeddings, vector database, hybrid search, BM25, reranking, semantic search, prompt engineering, prompt injection, evaluation, FastAPI, REST API, SSE streaming, React, TypeScript, SQLAlchemy, Alembic, ChromaDB, JWT, RBAC, Docker, CI/CD, pytest, GitHub Actions.
