# 1. Architecture

## The problem
Support teams own documents (policies, manuals, FAQs). Customers ask questions in their own words. A plain LLM will answer fluently but may invent policies. Verity retrieves the relevant passages, makes the model answer only from them, shows which passages it used, and refuses when the documents don't cover the question.

## System diagram
```mermaid
flowchart LR
  subgraph Browser
    UI[React + TS UI<br/>Chat / Evidence / Library]
  end
  subgraph API[FastAPI backend]
    R[Routers<br/>documents, chat, conversations, health]
    ING[IngestionService]
    CHAT[ChatService pipeline]
    RET[Retriever]
  end
  UI -- "REST + SSE (/api)" --> R
  R --> ING
  R --> CHAT
  ING --> PARSE[Parsing<br/>PyMuPDF / text]
  PARSE --> CHUNK[Chunker<br/>800 chars, 120 overlap]
  CHUNK --> EMB[Embedder<br/>MiniLM 384-d]
  EMB --> VS[(ChromaDB<br/>vectors, HNSW cosine)]
  CHUNK --> DB[(SQLite<br/>documents, chunks,<br/>conversations, messages)]
  CHAT --> RET
  RET --> EMB
  RET --> VS
  RET --> DB
  CHAT --> LLM[LLM adapter<br/>Gemini / OpenAI-compatible]
  CHAT --> DB
```

## Request lifecycle: "How long do I have to return a tent?"
```mermaid
sequenceDiagram
  participant U as Browser
  participant A as /api/chat/stream
  participant C as ChatService
  participant V as Chroma + SQLite
  participant L as LLM
  U->>A: POST {message, conversation_id?}
  A->>C: start_turn (validate, save user msg, load last N msgs)
  A-->>U: 200 text/event-stream
  C-->>U: event: meta {conversation_id}
  opt history exists
    C->>L: rewrite follow-up into standalone query
  end
  C->>V: embed query, top-k cosine search, join chunk text
  alt no chunk >= MIN_SCORE
    C-->>U: token (fixed "not found" reply), sources [], done(abstained)
  else
    C->>L: system rules + history + <documents>[n]...</documents> + question
    L-->>C: token stream
    C-->>U: event: token (many)
    C->>C: parse [n] citations, save assistant msg + sources snapshot
    C-->>U: event: sources, event: done
  end
```
Validation happens in `start_turn` *before* the stream starts, so bad input yields a normal HTTP 4xx instead of a 200 stream containing an error.

## Components and responsibilities
| Module | Responsibility |
|---|---|
| `app/main.py` | App factory, CORS, error → JSON mapping |
| `app/container.py` | Composition root: builds engine, embedder, vector store, services once |
| `app/config.py` | All settings from env/.env |
| `app/models.py` | ORM tables |
| `app/rag/parsing.py` | bytes → normalised page text, failing with `ParsingError` |
| `app/rag/chunking.py` | text → overlapping chunks with offsets and page ranges |
| `app/rag/embeddings.py` | text → unit vectors |
| `app/rag/vectorstore.py` | vector add / search / delete (Chroma) |
| `app/rag/retrieval.py` | query → ranked, thresholded chunks with filenames |
| `app/rag/prompts.py` | system prompt, context builder, rewrite prompt, injection heuristic |
| `app/rag/llm.py` | provider adapters with error mapping |
| `app/rag/pipeline.py` | the chat turn: rewrite, retrieve, gate, generate, cite, persist |
| `app/rag/ingestion.py` | register, process (background), delete, reindex |
| `app/api/*` | thin HTTP routers |

## Data model
```mermaid
erDiagram
  DOCUMENT ||--o{ CHUNK : has
  CONVERSATION ||--o{ MESSAGE : has
  DOCUMENT { string id PK  string filename  string sha256 UK  string status  int page_count  int chunk_count }
  CHUNK { string id PK  string document_id FK  int ordinal  text text  int page_start  int page_end }
  CONVERSATION { string id PK  string title  datetime updated_at }
  MESSAGE { string id PK  string conversation_id FK  string role  text content  json sources  bool abstained  text rewritten_query  int latency_ms }
```
Chunk vectors live in Chroma keyed by `CHUNK.id`. `MESSAGE.sources` is a JSON snapshot, not a foreign key (decision D13).

## Frontend architecture
`App` owns the conversation list and routing. One persistent `ChatView` serves both `/` and `/c/:id` (so a new conversation doesn't remount when its URL appears). `ChatView` holds messages, streaming state and the selected message; `EvidencePanel` renders the selected answer's sources; `Library` (admin-only route) handles upload, polling and delete. `lib/sse.ts` is the streaming client and parser; `lib/richtext.ts` turns answers into safe renderable blocks.

## Security posture (see also Part 2 below)
Input length caps; filename sanitising; upload size cap read incrementally; extension allow-list; SQL via ORM; React escaping (no `dangerouslySetInnerHTML`); LLM errors mapped so keys never reach clients; prompt delimiters + data-not-instructions rule. **Not yet:** rate limiting, login lockout, a prompt-injection evaluation, content scanning of uploads.

---

# Part 2 additions

## How a message is routed now
```mermaid
flowchart TD
  M[Customer message] --> AUTH{Signed in?<br/>owns conversation?}
  AUTH -- no --> E401[401 / 404]
  AUTH -- yes --> CLS[Intent + frustration score]
  CLS --> ESC{Already escalated?}
  ESC -- yes --> SILENT[Store message, bot stays silent,<br/>agent will reply]
  ESC -- no --> H{Asked for a human<br/>or frustration >= threshold?}
  H -- yes --> HAND[Mark escalated, fixed handoff reply]
  H -- no --> S{Greeting or thanks?}
  S -- yes --> CAN[Fixed friendly reply<br/>no retrieval, no LLM]
  S -- no --> C{First turn and<br/>cache hit?}
  C -- yes --> HIT[Stream cached answer + sources]
  C -- no --> RAG[Rewrite, retrieve, gate, LLM stream, citations]
  RAG --> AB{Abstained twice<br/>in a row?}
  AB -- yes --> HAND2[Append handoff offer, mark escalated]
  AB -- no --> DONE[Persist and finish]
```

## Conversation lifecycle
```mermaid
stateDiagram-v2
  [*] --> open
  open --> escalated: asks for human / frustration / 2 unanswered / button
  escalated --> resolved: agent resolves
  resolved --> open: customer writes again (bot resumes)
```
While `escalated`: the bot is silent, the customer polls every 5 s, agents reply from the inbox. Agent replies are excluded from the LLM's history.

## Data model additions
```mermaid
erDiagram
  USER ||--o{ CONVERSATION : owns
  USER ||--o{ FEEDBACK : gives
  MESSAGE ||--o{ FEEDBACK : receives
  USER { string id PK  string email UK  string password_hash  string role  bool is_active }
  CONVERSATION { string user_id FK  string status  string escalation_reason  datetime escalated_at  string assigned_agent_id FK }
  MESSAGE { string kind  string intent  float frustration  bool cached  text question  string author_id FK }
  FEEDBACK { string message_id FK  string user_id FK  string rating  text comment }
  ANSWER_CACHE { string key PK  text question  text answer  json sources  json cited  int hit_count }
```
`ANSWER_CACHE` is independent: its key already contains the knowledge-base hash and generation settings.

## Roles and what each may do
| Capability | user | agent | admin |
|---|---|---|---|
| Chat, own history, rate answers, ask for a human | yes | yes | yes |
| Agent inbox (read, reply, resolve) | no | yes | yes |
| Documents (upload/delete/reindex) | no | no | yes |
| Dashboard and user/role management | no | no | yes |

## New modules
`app/security.py` (hashing, JWT, role dependencies), `app/support/` (`intents.py`, `frustration.py`, `escalation.py`), `app/rag/cache.py`, `app/analytics.py`, `app/api/` (`auth.py`, `feedback.py`, `agent.py`, `admin.py`; `conversations.py` now owner-scoped). Frontend: `lib/auth.tsx`, `Login`, `AgentInbox`, `Dashboard`.

---

# Part 3 additions: final architecture

## Retrieval pipeline (hybrid)
```mermaid
flowchart LR
  Q[Query, rewritten if follow-up] --> E[Embed query]
  Q --> T[Tokenize: lowercase, drop stopwords, fold plurals]
  E --> D[Dense: Chroma HNSW top k x 3]
  T --> B[BM25: in-memory index top k x 3]
  D --> F[Reciprocal Rank Fusion<br/>sum of 1 / 60 + rank<br/>ties: dense rank, keyword rank, id]
  B --> F
  F --> V[Dense score for keyword-only candidates<br/>fetched from stored vectors]
  V --> R{Reranker on?}
  R -- yes --> X[Cross-encoder reorders top 10]
  R -- no --> G
  X --> G{Relevance gate:<br/>dense cosine >= MIN_SCORE<br/>or keyword coverage >= 0.75}
  G -- none pass --> A[Abstain, no LLM call]
  G -- some pass --> P[Prompt with numbered sources]
  P --> L[LLM stream]
  L --> C[Parse citations,<br/>check numbers against sources]
```
The BM25 index is rebuilt in memory whenever the knowledge-base hash changes (a document becomes ready or is deleted).

## Deployment topology
```mermaid
flowchart TB
  U[Browser] -- HTTPS --> H[Hosting platform / reverse proxy<br/>TLS, optional X-Forwarded-For]
  H --> C
  subgraph C[One container]
    S[FastAPI: /api/* and the built React app<br/>security headers, rate limits]
    M[(sentence-transformers model baked in)]
    DB[(/data volume: SQLite + Chroma)]
    S --- M
    S --- DB
  end
  S -- API key from env --> LLM[Gemini / OpenAI-compatible]
```

## Part 3 modules
`app/rag/lexical.py` (BM25 + index manager), `app/rag/retrieval.py` (fusion, gate), `app/rag/rerank.py`, `app/rag/grounding.py`, `app/rag/kb.py` (knowledge-base fingerprint shared by cache and BM25), `app/ratelimit.py`, `app/headers.py`, `backend/evaluation/` (datasets, metrics, suites, CLI), `backend/scripts/bench_retrieval.py`, `Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`.
