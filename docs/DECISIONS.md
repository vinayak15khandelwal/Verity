# Technical decisions and trade-offs

Format: decision → why → alternatives → trade-off/limits.

**D1. Product = grounded support desk (merge of IntelliBot + SmartAssist).** The two briefs share the same core (RAG over documents with memory). IntelliBot adds document upload + "answer only from sources"; SmartAssist adds intent, escalation, feedback and admin. One product with a clear job avoids two half-projects. *Limit:* Part 1 delivers only the shared core.

**D2. Own recursive chunker instead of LangChain's splitter.** Needs char offsets to map chunks to PDF pages for citations, and I want every line explainable. ~80 lines, 100% test-covered. *Alternative:* LangChain/LlamaIndex (more features, heavier, opaque). *Trade-off:* no token-aware or semantic chunking yet.

**D3. ChromaDB for vectors, SQLite as source of truth for text/metadata.** Chroma gives HNSW ANN, persistence and metadata filters with zero servers. Keeping text in SQLite means the vector index is rebuildable (`/documents/reindex`) and joins/deletes are relational. *Alternatives:* FAISS (no metadata/persistence story), pgvector (best at scale, needs Postgres), numpy brute force (fine <50k chunks, no HNSW to discuss). *Trade-off:* dual-write consistency. Ordering is SQLite flush → Chroma add → SQLite commit; delete does vectors first; orphans are detected and logged.

**D4. all-MiniLM-L6-v2 via sentence-transformers, 384-dim, L2-normalised.** Small, CPU-friendly, free, named in the brief. Normalising makes cosine = dot product. *Limits:* 256 word-piece input cap (hence ~800-char chunks), English-centric, mid-tier quality. *Not yet evaluated* against alternatives.

**D5. Collection name encodes the embedding model.** Vectors from different models are never mixed; switching models yields an empty index until `reindex`.

**D6. Synchronous FastAPI endpoints (threadpool) + BackgroundTasks for ingestion.** Work is dominated by blocking SDK/DB/CPU calls, so sync code in the threadpool is simpler and equally fast here. *Limit:* BackgroundTasks die with the process and have no retry; a real job queue (RQ/Celery/Arq) is the production answer if ingestion becomes heavy.

**D7. SSE for streaming, not WebSockets.** One-way server→client token stream over plain HTTP POST; works through proxies; trivial to test. Client uses `fetch` + `ReadableStream` (EventSource can't POST). *Limit:* no mid-stream client→server messages (not needed).

**D8. Two-layer abstention.** (1) Retrieval gate: if no chunk ≥ `MIN_SCORE`, return the fixed not-found reply *without calling the LLM* (cheaper, deterministic). (2) Prompt rule + sentinel string: if the model itself says not-found, it's detected and sources are hidden. *Limit:* the threshold is uncalibrated; both layers can fail (see interview notes).

**D9. Query rewriting only when history exists.** A follow-up like "and for students?" retrieves nothing useful on its own. One extra LLM call condenses it to a standalone query. On failure it falls back to the raw question. *Cost:* +1 call per follow-up.

**D10. Context placed in the final user turn, delimited and numbered; chunk text is stripped of our own tags.** Keeps evidence adjacent to the question, enables `[n]` citations, and blocks trivial delimiter-forgery from document content. *Limit:* this reduces, but cannot eliminate, prompt injection.

**D11. [SUPERSEDED by D17 in Part 2] Interim admin protection with a shared key (constant-time compare).** Documents shouldn't be world-writable even in Part 1. Replaced by real auth/roles in Part 2. *Limit:* single shared secret, no per-user audit, key held in `sessionStorage`.

**D12. Alembic migrations run at startup (`AUTO_MIGRATE`).** Schema is versioned from day one. *Limit:* auto-migrating on boot is fine for single-instance SQLite; multi-instance Postgres would run migrations as a deploy step.

**D13. Sources stored on each assistant message as a JSON snapshot.** History stays readable after a document is deleted. *Trade-off:* duplicated text; chunk IDs in the snapshot may dangle.

**D14. Provider interface with Gemini and OpenAI-compatible adapters.** Free-tier Gemini by default; any OpenAI-compatible server (incl. local) works. Errors are mapped so API keys/SDK details never leak to clients.

**D15. Hand-written safe rich-text renderer, not `react-markdown`.** Answers need only paragraphs, lists, bold and citation chips; returning data (not HTML) means React escapes everything. *Limit:* no tables/code blocks/links.

**D16. No LangChain / LangGraph / RAGAS in Part 1.** Nothing here needed them. Evaluation (possibly RAGAS plus a custom retrieval harness) is Part 3's job.

## Part 2 decisions

**D17. Real authentication: Argon2id + short-lived JWT bearer tokens; role re-read from the DB on every request.** Argon2id is the current recommended password hash (memory-hard). The token carries only the user id, so role changes and deactivation apply immediately instead of at expiry. One generic "Invalid email or password" and a dummy hash on unknown emails reduce account enumeration. *Alternatives:* httpOnly cookie sessions (token not readable by JS, but needs CSRF handling), server-side sessions (revocable, needs a store), OAuth/SSO. *Trade-offs:* token in `sessionStorage` is readable if XSS existed; no refresh tokens, so users sign in again after expiry (60 min); no token revocation list; no rate limiting or lockout yet (Part 3).

**D18. Three roles; self-registration always creates `user`; the first admin comes from env.** `user` = customer, `agent` = works the escalation inbox, `admin` = everything plus documents, dashboard, user management. Admins promote agents. The bootstrap admin is created only if the email has no account and is never overwritten, so restarting with a different env password cannot hijack or reset it. Admins cannot demote or deactivate themselves (avoids locking the last admin out).

**D19. Agent replies reach the customer by polling (5 s), not WebSockets.** No new infrastructure, works through any proxy, easy to test, and the SSE endpoint stays single-purpose. *Cost:* up to a few seconds of delay and constant small requests while escalated. *Upgrade path:* WebSocket or SSE push with a pub/sub backend when running more than one process.

**D20. Intent detection: rules first, embedding similarity as backup.** Greeting/thanks match only when the whole (short) message is social, so "hi, how do I reset my password?" still gets a grounded answer. "Talk to a human" uses verb-phrase rules (so "what are customer service hours?" does not escalate) plus similarity to example sentences for paraphrases. Greeting, thanks and handoff replies are fixed text and are stored with `kind=canned/handoff`, never presented as model output. *Limits:* English-only patterns; `INTENT_MIN_SCORE` is uncalibrated; no measured accuracy.

**D21. Frustration is a transparent heuristic, not a trained sentiment model.** Weighted cues (strong words, moderate phrases, punctuation runs, shouting) capped at 1.0, escalating at 0.6. It is explainable, instant, free and unit-testable. *Limits:* misses polite anger and sarcasm, can misfire on quoted text; precision/recall unmeasured. *Alternative:* a small sentiment classifier, a better fit once there is labelled data (Part 3).

**D22. Escalation policy.** Triggers: explicit request, frustration over threshold, two consecutive unanswered questions (the answer is followed by an offer of a human), or the button. While escalated the bot is silent and messages are stored for the agent. Resolving returns the conversation to the bot when the customer writes again. Agent messages are excluded from the LLM's history so the model never imitates or contradicts them.

**D23. Ownership returns 404, not 403.** A conversation that exists but belongs to someone else looks identical to one that does not exist, so IDs cannot be probed.

**D24. Exact-match answer cache whose key contains everything that can change the answer.** Key = hash(knowledge-base content hash, embedding model, chunking, top-k, threshold, LLM model, system-prompt hash, normalized question). Uploading or deleting a document, or changing any setting, makes old entries unreachable, so there is no invalidation step to forget. Only first-turn answers with at least one citation are cached (abstentions are cheap; follow-ups depend on history). Shared across users because answers are not personalized. *Limits:* exact match only (paraphrases miss); entries are never purged, only expire logically. *Alternative:* semantic cache keyed on embedding similarity: higher hit rate but a risk of serving a subtly wrong answer, so it needs an evaluation first.

**D25. Feedback and analytics.** One rating per user per answer, changeable. The asked question is stored on the assistant message so unanswered-question and negative-feedback reports need no joins to find the question text (it also becomes raw material for Part 3's evaluation set). Dashboard numbers are SQL aggregates computed on request, with no pre-aggregation, which is fine at this scale. *Limit:* group-by over a growing messages table will eventually need indexes or rollups.

**D26. Existing Part 1 conversations are not migrated to an owner.** They have `user_id = NULL` and are invisible to customers. Chosen over guessing an owner. Documented as a limitation.

## Part 3 decisions

**D27. Hybrid retrieval: dense + BM25 fused with Reciprocal Rank Fusion; default `hybrid`, unverified on the real model.** Dense embeddings capture meaning but can miss exact tokens (codes, names); BM25 is the reverse. RRF (`sum 1/(k+rank)`, k=60) needs no score calibration between them. Default is hybrid because it is the usual recommendation, **but it is not measured on MiniLM**: in the stand-in run hybrid scored below BM25-alone at hit@1, because equal-weight fusion lets a weak retriever drag down a strong one. The evaluation harness exists to settle this; set `RETRIEVAL_MODE=dense` if it does not help. *Alternative:* weighted fusion or a learned reranker.

**D28. BM25 implemented from scratch, in memory, rebuilt when the knowledge base changes.** About 80 lines, fully explainable, no new dependency. Measured: dense search stays near 2-5 ms up to 30k chunks while BM25 grows roughly linearly (about 43 ms at 30k, 2.9 s to build). *Limits:* linear scaling; the first query after a document change pays the rebuild; crude plural folding rather than real stemming. *Upgrade path:* SQLite FTS5 or a search engine beyond about 100k chunks.

**D29. Deterministic RRF tie-breaking (dense rank, then keyword rank, then id).** A flaky test showed that ties (common with small pools) were broken by random chunk UUIDs, making the ranking vary between runs. The dense rank wins ties because the relevance gate is built on its score.

**D30. Lexical rescue in the relevance gate.** A chunk found by keywords can pass the gate if it contains at least 75% of the query's content words, even when its dense cosine is below `MIN_SCORE`. This rescues exact-term queries (error codes) that dense scoring handles poorly. *Risk:* a short generic query can pass on coverage alone; the 0.75 value is an **uncalibrated** guess. It can be disabled (`LEXICAL_RESCUE_COVERAGE=1.01`).

**D31. Rate limiting and lockout are in memory, per process.** Zero infrastructure and easy to test (injectable clock). Multiplied by the number of workers; lost on restart. Lockout is keyed on (email, IP) so a stranger cannot lock the real owner out from another address; volume from one address is capped by the per-IP limit. `X-Forwarded-For` is trusted only when `TRUST_PROXY_HEADERS=true`. *Upgrade path:* Redis.

**D32. Optional cross-encoder reranker, off by default.** A cross-encoder reads (query, chunk) together and is more accurate than a bi-encoder but slower, so it only reorders the few fused candidates and does not affect the gate. It stays off until `evaluation.run retrieval --rerank` shows a gain on your documents. Untested against the real model here (tested with a double).

**D33. Deterministic "unsupported numbers" check instead of a runtime LLM judge.** A second LLM call per answer would double cost and latency on a free tier. The check flags numbers in the answer that appear in neither the sources nor the question (number words normalised). It is shown as a caution, never blocks an answer. *Limits:* a proxy, not faithfulness; false alarms when the model computes; blind to wrong words or wrong attributions.

**D34. Evaluation design.** Datasets are authored but machine-validated (gold passages must exist in one chunk). Deterministic checks first (key-fact regexes, cited-document match, abstention, unsupported figures); an LLM judge is optional and labelled noisy. Proportions carry Wilson 95% intervals. Threshold sweeps report the trade-off and tie-break toward the stricter gate. A stand-in-embedder run prints a warning, and LLM suites refuse to run without a key instead of fabricating output. *Biases acknowledged:* the author wrote system, documents and questions; the corpus is tiny.

**D35. Single-container deployment serving the SPA from FastAPI.** One origin (no CORS), one artifact, simple for Spaces/Render/Railway. Static serving resolves paths against the dist folder and never serves files outside it. Demo seeding (`SEED_SAMPLE_DOCS`) repopulates the library on ephemeral hosts. *Limits:* SQLite + embedded Chroma mean one instance; the image is large because of PyTorch; **the image and CI were not built or run in the authoring environment**.

**D36. Security headers as a pure ASGI middleware.** Starlette's `BaseHTTPMiddleware` can interfere with streaming responses; a plain ASGI wrapper adds headers without touching the body. CSP is same-origin only; `/docs` is exempt because it loads CDN assets. *Unverified in a real browser.*
