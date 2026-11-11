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
