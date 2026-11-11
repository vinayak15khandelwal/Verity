# Interview preparation: Verity (Parts 1 and 2)

**Rules for using this:** every answer below describes something that exists in the code today, unless it is explicitly marked *(not built)*. If an interviewer asks about a *(not built)* item, say it's a planned improvement and explain how you'd do it. Never claim measured results: **no evaluation scores exist yet**, and the real embedding model and LLM were not run in the build sandbox (see `PROJECT_STATE.md`).

★ = most probable questions. Learn those first.

## 30-second pitch
"Verity is a support chatbot that answers customer questions only from uploaded documents. PDFs, text and Markdown are chunked, embedded with MiniLM and stored in ChromaDB. At question time I retrieve the top passages, build a prompt with numbered sources, stream the model's answer over SSE, and show the exact passages it used. If nothing relevant is found it says so instead of guessing. It detects when a customer wants or needs a human and hands the conversation to an agent inbox, and admins get a dashboard built from real conversation data. The backend is FastAPI + SQLAlchemy/Alembic with JWT auth and roles, the frontend is React + TypeScript."

## A. Walkthrough and design

**★ A1. Walk me through the project end to end.**
Two flows. *Ingestion:* upload → validate (type, size, duplicate by SHA-256) → save a Document row as `processing` and return 202 → background task parses (PyMuPDF for PDFs), normalises text, chunks it (~800 chars, 120 overlap, tracking page ranges), embeds the chunks, writes chunk text to SQLite and vectors to Chroma, marks `ready`. *Chat:* validate and save the user message → if there's history, rewrite the question into a standalone query → embed → top-k cosine search in Chroma → join text from SQLite → drop chunks below a similarity threshold → if none, return a fixed "not found" reply without calling the LLM → otherwise build a delimited, numbered context, stream the answer, parse `[n]` citations, persist the message with a sources snapshot, and send `sources` + `done` events.

**★ A2. Why combine two projects, and what does each contribute?**
They share one core: RAG with memory. IntelliBot contributes document ingestion and strict grounding; SmartAssist contributes the support workflow (intent, escalation, feedback, admin). I built the shared core first so workflow features in Part 2 sit on a working pipeline instead of two disconnected demos.

**A3. Why not LangChain?**
I needed char offsets for page citations, wanted to explain every step, and the pipeline is small. LangChain would add abstraction I'd have to defend. Trade-off: I wrote chunking/prompting myself, so I own the bugs. I did find and fix one (B1).

**A4. Why is text in SQLite and vectors in Chroma?**
Chroma is good at nearest-neighbour search; SQLite is good at relational data, joins and cascade deletes. Keeping text in SQLite makes the vector index rebuildable (`reindex`) if I change the embedding model. Cost: two stores must stay consistent, so I order writes (SQLite flush → Chroma add → commit) and delete vectors first; orphans are detected and logged.

## B. RAG internals

**★ B1. What is an embedding and why cosine similarity?**
A vector that places semantically similar text close together. Cosine compares direction, not length: cos = a·b / (‖a‖‖b‖). I normalise vectors so cosine equals the dot product. Chroma returns distance = 1 − cosine, and I convert back to a similarity.

**★ B2. How did you choose chunk size and overlap?**
MiniLM truncates at 256 word-pieces, so chunks must be below that; ~800 characters is ~200 tokens. Overlap (120) stops facts straddling a boundary from being split. **These are reasoned defaults, not tuned values; I haven't run an experiment comparing sizes.** In Part 3 I'd sweep sizes on a labelled set and compare recall@k.

**★ B3. Explain your chunking algorithm.**
Recursive: split at the coarsest separator giving pieces ≤ size (paragraph, line, sentence, clause, word, hard cut), merge adjacent pieces up to size, then start each new chunk a few pieces back for overlap. Offsets are tracked so chunks map to pages.

**B4. What bug did you find in it?**
Overlap pieces were re-included even when the next piece couldn't fit with them, producing a staircase of shrinking duplicate chunks (299, 95, 35…). Fix: shrink the overlap until the next new piece fits. A regression test guards it. Good story: it shows tests catching a real defect.

**★ B5. How does retrieval work and what does `MIN_SCORE` do?**
Embed the query, ask Chroma for top-k, join metadata, keep chunks with similarity ≥ `MIN_SCORE`. If none remain I abstain without an LLM call. **0.30 is an uncalibrated starting point for MiniLM.** Proper calibration means plotting score distributions for answerable vs unanswerable questions and choosing a threshold for the precision/recall trade-off I want.

**B6. How do follow-up questions work?**
History (last 6 messages) goes to the LLM, but retrieval uses only text. So for follow-ups I run an LLM rewrite to a standalone query for retrieval; the original question is still what's answered. If the rewrite call fails I fall back to the raw question. Cost: one extra call per follow-up.

**★ B7. How do you reduce hallucinations?**
Layered, not solved: (1) retrieval gate with no-LLM abstain; (2) system prompt: use only the documents, reply with an exact sentence if absent, cite `[n]`; (3) temperature 0; (4) citation parsing ignores invalid numbers; (5) the UI shows the passages so a human can verify. Gap: a model can attach a valid citation to an unsupported claim. Detecting that needs a faithfulness evaluation *(not built)*.

**B8. What is HNSW?**
Hierarchical Navigable Small World: a layered graph; search greedily descends from sparse upper layers to dense lower ones, giving approximate nearest neighbours in about log time. Trade-off: a bit of recall for speed and memory. At my corpus size, exact search would also be instant.

**B9. Dense vs keyword vs hybrid retrieval?**
Dense handles paraphrase ("get my money back" ↔ "refund") but can miss exact tokens (SKUs, error codes). BM25 is the reverse. Hybrid fuses both (e.g. reciprocal rank fusion). *(Not built; planned for Part 3.)*

## C. Security and robustness

**★ C1. How do you handle prompt injection?**
Reduce, not eliminate: user text never enters the system prompt; documents are delimited and the model is told they're data; chunk text can't forge my `<document>` tags (tested); no tools or write access, limiting blast radius; a regex flags obvious attempts for logging only. I'd say plainly that regexes are bypassable. *(Not built: adversarial test corpus, output filtering.)*

**C2. What happens with bad uploads?**
Extension allow-list, size cap read incrementally (can't exhaust memory), empty file check, duplicate detection, filename sanitised against path traversal (tested). Corrupt, encrypted or scanned PDFs mark the document `failed` with a reason and the service keeps running (tested). *(Not built: malware/content scanning, OCR.)*

**★ C3. How is the API protected?** (Part 2 version; see section H for depth.)
JWT bearer auth with three roles. Every endpoint declares its role requirement; conversations are owned by their creator and other users get a 404; documents, dashboard and user management are admin-only; the inbox is agent/admin. Gaps I'd name unprompted: no rate limiting or login lockout yet, no token revocation, token in `sessionStorage`. *(Not built: rate limiting, lockout, refresh tokens, password reset.)*

**C4. How do LLM failures surface?**
Provider exceptions are mapped to safe messages (rate limit, bad credentials, timeout, generic), so keys/SDK details never reach clients. Non-streaming returns 502; streaming emits an `error` event. If the rewrite fails the pipeline degrades gracefully. With no API key configured the app still starts, uploads work, `/health` says "degraded", and chat returns a clear configuration error (never a fake answer).

## D. Backend and frontend

**★ D1. Why SSE instead of WebSockets?**
Traffic is one-way (server → client), it's plain HTTP so proxies behave, and it's simple to test. `EventSource` can't POST, so the client uses `fetch` + `ReadableStream` with a small parser that handles events split across network chunks (unit-tested).

**D2. Why validate before starting the stream?**
Once a 200 stream starts you can't change the status code. `start_turn` validates and persists the user message first, so bad input returns a real 4xx.

**D3. Why sync endpoints?**
Work is blocking (SDK, DB, CPU embedding). FastAPI runs sync handlers in a threadpool, and `StreamingResponse` iterates sync generators there too. Async would add complexity without benefit unless I switched to async SDKs/DB. Limit: threadpool size caps concurrency.

**D4. Why Alembic?**
Versioned, reviewable schema changes from day one. I autogenerate then read the migration; a test checks the migrated schema matches the ORM models.

**D5. How does the frontend avoid remounting on a new conversation?**
One persistent `ChatView` handles `/` and `/c/:id`. A ref records which conversation the component owns, so when the URL changes to the id I just created, it skips re-fetching history.

## E. Testing and honesty about results

**★ E1. How did you test an AI system?**
Layers: unit tests (chunking, parsing, prompt building, citation extraction, vector store); API-level tests that run the real pipeline with real SQLite/Chroma/PyMuPDF and a *scripted LLM double* that records exactly what was sent, to assert on prompts, history windows, rewriting, abstention and error paths; a live end-to-end smoke run over HTTP/SSE. Current totals: 127 backend + 16 frontend tests, plus a 35-check live end-to-end script (all executed and passing in the build sandbox).

**★ E2. What do those tests NOT tell you?**
Answer quality. The LLM was a double and the embedder in tests was a lexical stand-in, so nothing measures real relevance, faithfulness or latency. That's what the Part 3 evaluation is for. Saying this plainly is a strength.

**E3. What results can you quote?**
Only engineering facts: 127 backend + 16 frontend passing tests, ~94% backend line coverage, 35/35 scripted E2E checks. **No accuracy, latency (<5 s) or RAGAS numbers yet. Do not quote any.**

## F. Scenario questions

**★ F1. A user asks something the documents don't cover but sounds related. The bot answers anyway. Why, and what do you do?**
Likely a chunk scored above the threshold but doesn't actually answer the question, and the model extrapolated. Steps: log query, scores, retrieved text; check whether the prompt's not-found rule was followed; add the case to an evaluation set; consider raising `MIN_SCORE`, adding reranking, or a faithfulness check. Be honest that the threshold is uncalibrated.

**F2. Answers are slow. How do you find out why?**
Per-stage timing: logs already show retrieval ms; add rewrite and generation timings. Common culprits: extra rewrite call on follow-ups, model "thinking" time (I expose `GEMINI_THINKING_BUDGET`), large context, cold embedding model. Fixes: skip rewrite for standalone questions, cache, smaller model, fewer chunks.

**F3. Library grows to 1M chunks. What breaks?**
Chroma embedded mode and single-process SQLite become limits; ingestion in BackgroundTasks is fragile; reindex is synchronous. Move to Postgres + pgvector or a vector DB service, a job queue for ingestion, batching, and metadata filtering/tenant partitioning. *(Not built.)*

**F4. Two people upload the same file / delete a document mid-chat?**
Duplicate → 409 via SHA-256 uniqueness. Deleting removes vectors first then rows; old messages keep a sources snapshot so history still renders (tested).

**F5. Free-tier rate limit hits during a demo.**
Follow-ups cost two calls (rewrite + answer). The error is mapped to a friendly "rate-limited" message; the rewrite falls back to the raw question. Mitigation: caching and a lower-traffic model *(cache not built)*.

## H. Authentication and authorization (Part 2)

**★ H1. Walk me through your authentication.**
Register or log in with email + password. Passwords are hashed with Argon2id (memory-hard, library defaults) and never stored or logged in plain text. The server returns a signed JWT (HS256, 60 min) containing only the user id. The browser sends it as `Authorization: Bearer`. On every request I verify the signature and expiry, then load the user from the database and check `is_active`, so role changes and deactivation take effect immediately rather than at token expiry. Login failures return one generic message and burn a dummy hash for unknown emails to reduce account enumeration.

**★ H2. Where do you store the token and what's the trade-off?**
`sessionStorage`: gone when the tab closes, simple, works with `fetch` streaming. Downside: JavaScript can read it, so an XSS bug would leak it. Mitigations: answers are rendered as data (never `dangerouslySetInnerHTML`), short expiry. The alternative is an httpOnly SameSite cookie, which JS can't read but then needs CSRF protection. I chose the simpler option knowingly and would revisit with refresh tokens in production.

**H3. How does authorization work, and how do you stop users reading each other's chats?**
`require_roles(...)` dependencies guard routes (user/agent/admin). Ownership is enforced in queries (`WHERE user_id = :me`), and a conversation that belongs to someone else returns the same 404 as a missing one so IDs can't be probed. A test creates two users and tries read, delete, chat-into, stream-into and escalate across accounts. A role matrix test checks anonymous/user/agent/admin against each endpoint group.

**H4. Why not trust the role inside the JWT?**
Then a demoted or deactivated user would keep their privileges until the token expired. Reading the user row per request costs one indexed primary-key lookup and gives instant revocation of roles. The cost is that tokens aren't fully stateless. *(Not built: a token deny-list or refresh-token rotation.)*

**H5. How do you bootstrap the first admin safely?**
From env vars at startup, only if that email has no account, never overwriting an existing one (a test restarts with a different password and checks the original still works). Self-registration always yields the plain `user` role, tested by sending `"role": "admin"` in the body. Admins can't demote or deactivate themselves.

**H6. What attacks did you test the JWT handling against?**
Missing, garbage, expired, wrong-secret, and `alg=none` tokens. I also did a mutation check: disabling signature verification makes the forged-token test fail, which shows the test really guards it. I'd also mention that PyJWT already refuses `alg=none` when a key is supplied, so that mutant alone proved nothing.

## I. Intents and escalation (Part 2)

**★ I1. How does the bot decide it should hand over to a human?**
Four triggers: (1) the customer asks for a human (verb-phrase rules, with similarity to example sentences as a backup for paraphrases); (2) a heuristic frustration score reaches 0.6; (3) two consecutive questions are unanswered ("not in the documents"); (4) the customer presses "Talk to a human". Then the conversation is marked escalated, a fixed handoff message is stored, the bot goes silent, and the conversation appears in the agent inbox.

**★ I2. Why rules first, embeddings second?**
Rules are precise, instant, free and explainable for closed phrases like greetings. Embeddings generalise to paraphrases but need a threshold I haven't calibrated. So rules decide whenever they can, and similarity only widens "wants a human". A false escalation is annoying but cheap; the system is biased toward answering.

**★ I3. How did you avoid a greeting hijacking a real question?**
Greeting/thanks match only when the *whole* message is social and short (≤ 6 words), so "hi, how do I reset my password?" and "thanks but that doesn't answer my question" go to retrieval. Likewise "what are customer service hours?" does not escalate because the escalation rules need verb phrases like "talk to / connect me to". These cases are in the test table.

**★ I4. How do you detect frustration? How good is it?**
A weighted keyword/punctuation/shouting heuristic capped at 1.0: strong words (+0.6), moderate phrases (+0.35), punctuation runs (+0.2), all-caps (+0.2). It's transparent and testable, but **it is not a trained model and I haven't measured its accuracy**; it misses polite anger and sarcasm. In Part 3 I'd label real messages and measure precision/recall, or train a small classifier.

**I5. What happens inside an escalated conversation?**
The bot stops answering; customer messages are still stored. Agents see a queue (oldest waiting first), read the transcript, reply, and mark resolved. The customer's page polls every 5 s and shows agent replies. If the customer writes after resolution the conversation returns to the bot. Agent messages are excluded from the LLM's history so the model never imitates or contradicts a human.

**I6. Why polling instead of WebSockets?**
No extra infrastructure, works behind any proxy, trivial to test; a few seconds of delay is acceptable for support chat. Cost: constant small requests. I'd move to push (WebSocket/SSE + a pub/sub backend) when scaling to multiple processes. *(Not built.)*

**I7. Scenario: a customer is rude but the question is answerable.**
With a strong frustration score they're handed to a human rather than answered. That's a policy choice (SmartAssist brief: frustration → handoff). If too aggressive I'd require frustration *plus* a failed answer, and I'd tune the threshold with labelled data.

## J. Caching, feedback, analytics (Part 2)

**★ J1. How does your cache stay correct when documents change?**
The key hashes the normalized question *together with* the knowledge-base content hash (the SHA-256 of every ready document), embedding model, chunk settings, top-k, threshold, LLM model and the system-prompt hash. Upload or delete a document, or change any setting, and old keys can never match, so there is no invalidation step to forget. Tests cover upload, delete, TTL expiry and disabling.

**J2. What do you cache and what not?**
Only first-turn questions (no history) whose answer has at least one citation. Follow-ups depend on history, and abstentions are cheap. It's exact-match on normalized text (case, spacing, trailing punctuation), shared across users because answers aren't personalized. A semantic cache would hit more often but risks serving a subtly wrong answer, so it needs an evaluation first. *(Not built.)*

**J3. What does the cache save and what can you claim about it?**
It skips retrieval and the LLM call on a hit, which matters for free-tier quotas. **I have no measured hit rate or latency from real traffic**; the dashboard reports the real hit rate once there is usage. Don't quote the millisecond figures from the stub-based smoke test.

**J4. What does the dashboard show and is any of it estimated?**
Nothing is estimated: counts and averages are SQL aggregates over stored conversations (answered vs "not in documents", average generation time excluding cache hits, cache hit rate, feedback, messages per day, escalation reasons, intents). The most useful panel is "questions the documents couldn't answer", a ranked list of knowledge-base gaps. Limit: group-by over a growing messages table will eventually need rollups.

**J5. How does feedback work?**
Helpful / Not helpful on a model answer; one rating per user per message, changeable (unique constraint + upsert); you can only rate answers in your own conversations. The asked question is stored on the answer, so "recent not-helpful ratings" shows what was asked, and these logs become raw material for the Part 3 evaluation set.

## K. Part 2 scenarios and honesty checks

**★ K1. Two users ask the same question at the same time. Any issue?**
Both may miss the cache and both call the LLM (no request coalescing); the second `put` merges over the first. Harmless but wasteful; single-flight locking would fix it. *(Not built.)*

**K2. You deploy a new document while a customer has an escalated chat open. Effects?**
None on the escalated conversation (the bot is silent). New questions see the new knowledge base, and cached answers keyed to the old document set stop matching.

**K3. How do you migrate existing data?**
Alembic migration 0002 adds columns with server defaults, was tested on a database that already held Part 1 rows, then downgrade and re-upgrade, with a foreign-key integrity check. Pre-existing conversations have no owner and become invisible to customers. I chose not to guess owners.

**K4. What can you NOT claim after Part 2?**
No RAG quality metrics, no intent or frustration accuracy, no real-world cache hit rate or latency, no browser-tested UI, no load testing, no rate limiting. Say what exists: 127 backend tests (~94% coverage), 16 frontend tests, a 35-check live end-to-end run.

## L. Before the interview
Can I draw the chat flow *and* the escalation flow from memory? Can I explain why the cache key includes the knowledge-base hash? Can I explain role re-reading vs trusting the token? Can I list what is NOT built? If yes, you're ready for Parts 1 and 2.
