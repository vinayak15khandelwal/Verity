# Five-minute demo plan

**Goal of the demo:** show a grounded, honest assistant and the engineering behind it, not a chatbot that "knows everything".

## Before you start (10 minutes, once)
1. Start the app (`docker compose up` or the two dev servers), sign in as the admin, check `/api/health` says `ok`.
2. Upload the five files from `sample_docs/` and wait for **Ready**. Register two more accounts: a customer (private window) and promote another to **agent** from Dashboard, Users.
3. **Rehearse every question below once with your real API key**, because answers depend on the real model. Note any that misbehave and drop them. Free-tier limits are small, so do not rehearse more than needed.
4. Keep the architecture diagram (`docs/01-architecture.md`) open in a tab.

## Script
| Time | Do | Say |
|---|---|---|
| 0:00 | Slide/diagram | "Support bots invent policies. Verity answers only from your documents, shows the passage it used, and hands over to a human when it should." |
| 0:30 | Admin, **Library**: upload one PDF live | "Parsed with PyMuPDF, chunked with my own overlap-aware chunker that tracks page numbers, embedded with MiniLM, indexed in Chroma; SQLite stays the source of truth." |
| 1:15 | Customer: *"How long do I have to return a tent I've slept in?"* then click a **citation chip** | "Streamed over SSE. Each citation opens the exact passage, page and similarity score." |
| 2:00 | Follow-up: *"And what about one I haven't used?"* | "History alone would retrieve nothing, so the question is rewritten into a standalone query first." |
| 2:30 | *"Do you price match competitors?"* | "Not in the documents, so it says so instead of guessing. This is the feature that matters most for trust." |
| 3:00 | *"I want to talk to a human"*, then the **Agent inbox** window: read and reply, customer window shows it | "Escalation is rule-based plus an embedding backup; the bot goes silent and a human takes over." |
| 3:45 | Admin **Dashboard** | "Every number is computed from stored conversations. The most useful panel is questions the documents could not answer: your knowledge-base gaps." |
| 4:15 | Diagram + one honest sentence | "I built an evaluation harness with labelled sets and confidence intervals. I report only what I measured, and I can show you the gaps." |
| 4:45 | Ask for questions | |

## If something goes wrong
- **LLM rate limit or outage:** repeat an already-asked *first* question: the answer cache serves it instantly (a nice thing to point out). Otherwise show retrieval and abstention, which need no LLM.
- **Wrong answer live:** say what the evidence panel shows, point at the cited passage, and use it to explain the evaluation harness. Do not argue with the output.

## Likely questions, and where the answer is
Architecture and a request walkthrough: `01-architecture.md`. Why hybrid and what you measured: `EVALUATION.md`. Security: `SECURITY.md`. Everything else: `INTERVIEW_PREP.md`.

## Do not say
Any accuracy, latency or "reduced hallucinations by X%" figure unless you produced it with `python -m evaluation.run`. Do not claim Docker deployment works until you have built the image yourself.
