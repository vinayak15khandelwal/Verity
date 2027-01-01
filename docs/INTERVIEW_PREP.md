# Interview preparation: Verity (all three parts)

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
Dense handles paraphrase ("get my money back" ↔ "refund") but can miss exact tokens (SKUs, error codes). BM25 is the reverse. Hybrid fuses both with reciprocal rank fusion. **Built in Part 3: see section M.**

## C. Security and robustness

**★ C1. How do you handle prompt injection?**
Reduce, not eliminate: user text never enters the system prompt; documents are delimited and the model is told they're data; chunk text can't forge my `<document>` tags (tested); no tools or write access, limiting blast radius; a regex flags obvious attempts for logging only. I'd say plainly that regexes are bypassable. *(Not built: adversarial test corpus, output filtering.)*

**C2. What happens with bad uploads?**
Extension allow-list, size cap read incrementally (can't exhaust memory), empty file check, duplicate detection, filename sanitised against path traversal (tested). Corrupt, encrypted or scanned PDFs mark the document `failed` with a reason and the service keeps running (tested). *(Not built: malware/content scanning, OCR.)*

**★ C3. How is the API protected?** (Part 2 version; see section H for depth.)
JWT bearer auth with three roles. Every endpoint declares its role requirement; conversations are owned by their creator and other users get a 404; documents, dashboard and user management are admin-only; the inbox is agent/admin. Gaps I'd name unprompted: no token revocation, token in `sessionStorage`, rate limits are in-memory per process. Rate limiting and lockout exist since Part 3 (section O). *(Not built: refresh tokens, password reset, MFA, Redis-backed limits.)*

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
Layers: unit tests (chunking, parsing, prompt building, citation extraction, vector store); API-level tests that run the real pipeline with real SQLite/Chroma/PyMuPDF and a *scripted LLM double* that records exactly what was sent, to assert on prompts, history windows, rewriting, abstention and error paths; a live end-to-end smoke run over HTTP/SSE. Current totals: 182 backend + 16 frontend tests, plus a 38-check live end-to-end script (all executed and passing in the build sandbox).

**★ E2. What do those tests NOT tell you?**
Answer quality. The LLM was a double and the embedder in tests was a lexical stand-in, so nothing measures real relevance, faithfulness or latency. That's what the Part 3 evaluation is for. Saying this plainly is a strength.

**E3. What results can you quote?**
Only engineering facts: 182 backend + 16 frontend passing tests, ~94% backend line coverage, 38/38 scripted E2E checks (see section Q for what else was and was not measured). **No accuracy, latency (<5 s) or RAGAS numbers yet. Do not quote any.**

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
(Part 2 view; Part 3 changes this, see section Q.) No RAG quality metrics, no real-world cache hit rate or latency, no browser-tested UI, no load testing. Say what exists: 182 backend tests (~94% coverage), 16 frontend tests, a 38-check live end-to-end run.

## L. Before the interview
Can I draw the chat flow *and* the escalation flow from memory? Can I explain why the cache key includes the knowledge-base hash? Can I explain role re-reading vs trusting the token? Can I list what is NOT built? If yes, you're ready for Parts 1 and 2.

---
# Part 3 sections

## M. Hybrid retrieval, fusion and reranking

**★ M1. Why hybrid retrieval, and how did you combine the two?**
Dense embeddings match meaning ("get my money back" to "refund") but can miss exact tokens (error codes, names). BM25 matches exact words but not paraphrases. I run both, each fetching top `k x 3`, then fuse with **Reciprocal Rank Fusion**: score = sum over rankings of `1/(60 + rank)`. RRF uses ranks, not scores, so I never have to calibrate BM25 scores against cosine similarities. Then I apply the relevance gate and take the top k.

**★ M2. Explain BM25.**
For each query word: an IDF weight (rare words count more) times a saturating term-frequency factor (the 5th occurrence adds less than the 1st), normalised for document length: `idf * tf*(k1+1) / (tf + k1*(1 - b + b*len/avglen))` with k1=1.5, b=0.75. I implemented it from scratch (about 80 lines) so I can explain it; I measured that it scales roughly linearly (about 43 ms at 30,000 chunks versus 4 ms for HNSW), so beyond about 100k chunks I'd move to SQLite FTS5 or a search engine.

**★ M3. Did hybrid actually improve retrieval?** (the honest answer is valuable)
I don't know yet for the real model. I built the harness and the default is hybrid because that's the usual recommendation, but **the only measurement I could run was with a deliberately weak stand-in dense retriever, and there hybrid scored below BM25 alone (hit@1 0.63 vs 0.87)**, because equal-weight fusion lets a weak retriever hurt a strong one. That is exactly why the default is something to verify with `evaluation.run retrieval --embedder real`, not to assume. If dense is as good or better, I set `RETRIEVAL_MODE=dense`.

**M4. What is the "lexical rescue"?**
The relevance gate normally needs a dense cosine above `MIN_SCORE`. An opaque code like "E-4412" may score low densely, so a chunk containing at least 75% of the query's content words can pass on keyword evidence. Trade-off: a short generic query could pass on coverage; 0.75 is an uncalibrated guess and can be disabled.

**M5. What does a cross-encoder reranker do, and why is it off?**
A bi-encoder embeds query and chunk separately (fast, coarse); a cross-encoder reads the pair together and scores relevance directly (slower, more accurate), so I only apply it to the ~10 fused candidates. It's off by default because I haven't shown it helps on my documents; the harness can compare `hybrid` vs `hybrid+rerank`. It was tested with a double, not the real model.

**★ M6. Tell me about a bug you found in this.** (strong story)
A new test for fusion failed about half the time on unchanged code. I dumped both rankings across fresh runs: identical. The cause was an exact tie in the fused scores (keyword rank 2 and dense rank 2 both score 1/62) broken by the chunk id, which is a random UUID, so the same question could rank differently after a restart. I made the tie-break deterministic (dense rank, keyword rank, id), added a test that pins it, and redesigned the original test around a strict difference. A flaky test is a bug report.

## N. Evaluation (the section interviewers probe hardest)

**★ N1. How did you evaluate the system?**
I built a harness with labelled sets: 38 answerable questions with gold passages (machine-checked to exist in one chunk), 13 unanswerable, 33 intent messages, 30 frustration messages, 12 injection cases, over a 9-document corpus with distractors. Metrics: hit@k and MRR for retrieval, a threshold sweep for the abstention gate, accuracy/precision/recall for intents and frustration, deterministic answer checks (key-fact regexes, cited-document match, unsupported figures), an optional LLM judge for faithfulness, and an injection smoke test. Every proportion has a Wilson 95% confidence interval.

**★ N2. What are the results?**
Only what I could actually run without the real model or LLM: BM25 hit@1 0.87 (33/38, CI 0.73 to 0.94), rule-based intent accuracy 0.88 (29/33), frustration heuristic precision 0.83 and recall 0.67 at the 0.6 threshold. Dense, hybrid, reranked, generation, faithfulness and injection numbers **don't exist yet**: the commands are documented and I'd run them first thing. I'd rather say that than quote a number I made up.

**★ N3. What are the weaknesses of your evaluation?**
I wrote the system, the documents and the questions, so results are optimistic (the questions use the documents' vocabulary); the corpus is 16 chunks so hit@5 is nearly trivial and hit@1/MRR are what matter; the sets are small, hence the confidence intervals; English only; single-turn; the LLM judge is the same model judging itself and is biased toward fluent text. The fix is 100+ independently written, real questions.

**N4. How do you pick the abstention threshold?**
Sweep `min_score` and plot two things that trade off: answerable questions still answered correctly (don't refuse real questions) and unanswerable questions wrongly answered (don't invent answers). Pick by cost: for support a wrong answer is usually worse than a refusal, so I break ties toward the stricter gate. `0.30` in the code is an uncalibrated placeholder until I run it on MiniLM.

**N5. You found a lower frustration threshold scored better. Did you change it?**
No. F1 peaked at 0.35 on my 30 hand-written messages, but at 0.35 a single moderate cue ("not helpful") would escalate. That is a product decision that needs real conversations, not a self-authored set. Reporting the sweep without retuning to my own test set avoids overfitting.

**N6. What does a faithfulness score tell you? What doesn't it?**
The share of an answer's claims supported by the retrieved passages. It doesn't tell you the retrieval was right, the answer was complete, or the judge was reliable. LLM judges are noisy and prefer fluent text, so I use them to compare configurations, not as truth. My deterministic proxies (key facts, citation match, unsupported figures) are cheaper and reproducible but narrower.

**N7. How would you evaluate retrieval separately from generation, and why?**
Because the LLM can only answer from what is retrieved, hit@k is the ceiling for answer quality. If hit@3 is low, no prompt will fix it; if hit@3 is high but answers are wrong, look at the prompt or model. Separate metrics let you tell which half is broken.

**★ N8. What is the unsupported-numbers check?**
A deterministic hallucination proxy: numbers in the answer that appear in neither the retrieved passages nor the customer's question are flagged, with number words normalised ("five" = 5). It shows a caution, never blocks. It's a proxy: it misses wrong words and wrong attribution and raises false alarms when the model computes ("45 days" to "6 weeks"). I chose it over a runtime LLM judge because that would double cost and latency on a free tier.

## O. Security hardening

**★ O1. What did you add for abuse and brute force?**
A sliding-window rate limiter (chat 20/min per user, login/register per IP, uploads per admin) returning 429 with `Retry-After`, and a login lockout after 5 failures per (email, IP) for 15 minutes that refuses even the correct password. Keying on both avoids the classic problem where a stranger locks the real owner out from elsewhere. `X-Forwarded-For` is trusted only when I say a proxy I control sets it, otherwise a client could spoof an address to dodge limits (tested).

**O2. What's the limitation of that design?**
Counters are in memory per process: with N workers the effective limit is N times higher, and they reset on restart. Redis is the production answer. It's fine for the single-container deployment I ship.

**O3. What security headers and why?**
CSP restricting everything to the same origin and forbidding framing, `nosniff`, `X-Frame-Options: DENY`, no-referrer, and HSTS in production. Implemented as pure ASGI middleware because Starlette's `BaseHTTPMiddleware` can interfere with streaming responses. **Caveat:** the CSP has not been exercised in a real browser.

**★ O4. How did you handle the dependency audit?**
`npm audit` was clean. `pip-audit` reported advisories in `chromadb` and `orjson` with no fixed versions. I read the advisory text instead of just counting: the four Chroma CVEs concern Chroma's HTTP server (REST endpoints, its RBAC provider, `trust_remote_code`), and I only use it embedded in-process; orjson is a transitive dependency and I only hand Chroma IDs and vectors. So I assessed them as not reachable in this configuration, documented that as an assessment from advisory text (not a guarantee), and the CI audit job re-checks periodically.

**O5. How did you check your security tests were real?**
Mutation spot-checks: break a control on purpose and confirm a test fails. I did it for cache invalidation, ownership, JWT signature verification, the rate-limit boundary, lockout reset, SPA path confinement, headers, grounding and fusion. One mutant survived (removing the keyword ranking), which showed a gap that I closed. Another "survivor" (allowing `alg=none`) was fine because PyJWT already refuses `none` when a key is given, so I used a stronger mutant (signature verification off).

**O6. How do you handle prompt injection now?**
Same structural defences as before (user text never in the system prompt, delimited documents declared as data, no tools, chunk text can't forge delimiters) plus a 12-case injection suite (direct overrides, prompt leak, role-play, three poisoned-document cases, exfiltration). The checker itself is tested by a deliberately vulnerable model double that it must fail. **Resilience against a real model is unmeasured until I run the suite.**

## P. Deployment and operations

**P1. How is it deployed?**
One container: a multi-stage Dockerfile builds the frontend, installs CPU-only PyTorch and the backend, bakes the MiniLM model into the image, and FastAPI serves both the API and the built SPA from one origin. Data in a `/data` volume (SQLite + Chroma). **I couldn't build the image in my environment (no Docker daemon)**; I verified the files it copies exist and ran the app in production mode as a single process (headers, SPA fallback, traversal, seeding, refusal to start without a strong `JWT_SECRET`).

**P2. Why can't it scale horizontally, and what would you change?**
SQLite and embedded Chroma are single-process stores, and rate limits are in memory. For multiple instances: Postgres (+ pgvector or a vector service), Redis for limits and the cache, a job queue for ingestion, and a shared lexical index. That's a different architecture, not a config change.

**P3. What does CI do?**
Backend tests (skipping the heavy PyTorch install because tests use a lexical test embedder and a scripted LLM), frontend typecheck/tests/build, an informational dependency audit, and a `docker build`. I wrote it but haven't executed it.

**P4. Why seed demo documents on startup?**
Free hosting tiers often have ephemeral disks, so a demo would otherwise restart empty. Seeding is idempotent (only when the library is empty), and off by default.

## Q. Final honesty checklist (what you can and cannot claim)
**Can claim (executed here):** 182 backend + 16 frontend tests, ~94% backend coverage, a 38-check live end-to-end run, mutation spot-checks, three migrations tested on prior data, BM25 retrieval 0.87 hit@1 on my set, intent rules 0.88 accuracy, frustration precision 0.83/recall 0.67, retrieval micro-benchmark, dependency audit triage, a working evaluation harness.
**Cannot claim:** any dense/hybrid/rerank result, answer correctness or faithfulness, latency under 5 s, prompt-injection resilience on a real model, that hybrid or reranking helps, that Docker/CI work, that the UI or CSP work in a browser, or anything about load or multi-instance behaviour.

## R. Scenario questions (Part 3)
**★ R1. Hybrid returns worse results than dense on your data. What now?**
Check which queries regress with the report's per-kind breakdown; try weighted fusion or a smaller keyword pool; consider that the keyword index tokenisation may be wrong for the domain; if it doesn't help, `RETRIEVAL_MODE=dense`. The point of the harness is making that a data decision.

**R2. A customer says the bot gave a wrong refund window.**
Open the conversation: see the retrieved sources and scores, whether the answer was flagged for unsupported figures, whether a cached answer was served (the cache key includes the document hash, so a stale one shouldn't be), and the rewritten query. Add the case to the evaluation set. If the document itself changed, check the knowledge-base version.

**R3. Traffic grows 100x.**
Retrieval itself is cheap (HNSW is flat in my benchmark); cost and quota are the LLM calls, so the cache and rewrite-skipping matter. Then the single-instance limits above, rate limits to Redis, ingestion to a queue, keyword search off the in-process index.

**R4. Someone uploads a document containing hidden instructions.**
The delimiters and the data-not-instructions rule reduce the risk; the model has no tools, which limits the damage; the poisoned-document injection cases test this against the real model *(unmeasured until run)*. Uploads are admin-only, which shrinks the attack surface; I'd add review before indexing for a larger team.
