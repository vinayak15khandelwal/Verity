# Verity

**An AI support chatbot that answers only from your documents, shows the exact passage it used, says "not in your documents" instead of guessing, and hands over to a human agent when it should.**

Built end to end: FastAPI, React + TypeScript, ChromaDB, hybrid (dense + BM25) retrieval, SQLAlchemy/Alembic, JWT auth with roles, an agent inbox, an analytics dashboard, an evaluation harness and a hardened, containerised deployment.

**Part 3.5** adds customer topic discovery, handoff summaries and editable, cited agent drafts. The [Part 3 baseline](docs/EVALUATION.md) ran on Windows 11 with MiniLM and `gemini-3.5-flash-lite`. Hybrid retrieval ranked the gold passage first on **34/38** questions (Wilson 95% CI 0.76–0.96) and reached **0.939 MRR@10**. The limited generation run matched all required facts on 10/10 questions and abstained on 10/10 unsupported queries (each CI 0.72–1.00). Answerable p50/p90 was 607/791 ms.

The baseline passed 7/7 local Docker checks, including SPA routes, same-origin CSP, seeded data, login and live chat. [All four CI jobs passed on 31f8aa6](https://github.com/vinayak15khandelwal/Verity/actions/runs/53136272750). Part 3.5 has 196 backend tests, 18 frontend tests and 38 HTTP/SSE checks. See [project state](docs/PROJECT_STATE.md) for the test environments.

## What it does
- **Discover documents.** Open a new chat and choose a topic to preview its opening passage. Ask “What topics do you cover?” to browse indexed documents without consuming a model request or increasing the unanswered count.
- **Review a draft.** In an escalated thread, agents see the reason, unanswered questions and concise notes. Choose **Draft reply from docs**, check the cited passages, edit the text and press **Send reply**. An unsupported draft leaves the editor empty.
- **Grounded answers.** Upload PDF / TXT / Markdown. Answers are streamed with `[n]` citations; click one to see the source passage, file, page and similarity score. Follow-up questions work (history window plus query rewriting).
- **Honest refusals.** If the documents do not cover the question, Verity says so. A relevance gate skips the LLM entirely when nothing relevant is retrieved. Answers that state figures absent from their sources get a visible caution.
- **Hybrid retrieval.** MiniLM embeddings in ChromaDB (HNSW cosine) plus a from-scratch BM25 index, combined with Reciprocal Rank Fusion; optional cross-encoder reranking.
- **Human handoff.** Detects greetings/thanks and requests for a human; escalates frustrated customers and repeated "not found" answers; agents reply from an inbox and the customer sees it in the chat.
- **Accounts and roles.** Customer, agent, admin. Conversations are private to their owner.
- **Admin tools.** Dashboard computed from real conversations (including a ranked list of questions the documents could not answer), document library, user and role management.
- **Hardening.** Argon2id passwords, short-lived JWTs, rate limits, login lockout, CSP and security headers, upload limits, prompt-injection mitigation.
- **Cache.** Exact-match answer cache that invalidates itself when the documents or settings change.

## Architecture
```mermaid
flowchart LR
  UI[React + TypeScript] -- "REST + SSE" --> API[FastAPI]
  API --> ING[Ingestion: parse, chunk, embed]
  API --> CHAT[Chat pipeline]
  ING --> VS[(ChromaDB vectors)]
  ING --> DB[(SQLite: text, users,<br/>conversations, feedback)]
  CHAT --> INT[Intent / frustration / escalation]
  CHAT --> RET[Hybrid retrieval: dense + BM25 + RRF]
  RET --> VS
  RET --> DB
  CHAT --> LLM[Gemini / OpenAI-compatible]
```
Diagrams for the request lifecycle, retrieval pipeline, escalation states, data model and deployment topology are in [`docs/01-architecture.md`](docs/01-architecture.md).

## Quick start (local development)
Use Python 3.12 and Node 22.22.2+ on the 22.x line or 24.15+ on the 24.x line. Installing backend dependencies brings in PyTorch. The first local start downloads MiniLM.
```bash
# 1. Configuration
cp .env.example backend/.env        # Windows: copy .env.example backend\.env
# edit backend/.env: GEMINI_API_KEY, JWT_SECRET, BOOTSTRAP_ADMIN_EMAIL / BOOTSTRAP_ADMIN_PASSWORD

# 2. Backend
cd backend
python -m venv .venv
. .venv/bin/activate                # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000      # migrations run automatically

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173 (proxies /api to :8000)
```
Sign in with the bootstrap admin, open **Library**, upload the files in [`sample_docs/`](sample_docs/), then ask *"How long do I have to return a tent I've slept in?"* or *"How do I reset my password?"*. To try the roles, register a second (customer) account in a private window, promote a third to *agent* under **Dashboard, Users**, ask *"I want to talk to a human"*, and reply from the **Agent inbox**. API docs: http://localhost:8000/docs.

## Run with Docker
```bash
# Configure backend/.env first. Keep existing keys and database settings.
docker compose up --build
```
The image downloads MiniLM before enabling offline mode. During the build it loads the cached model again as the unprivileged runtime user with networking disabled. See [deployment](docs/DEPLOYMENT.md).

## Tests and evaluation
Run each command from the repository root. Existing .env entries override defaults. For the calibrated configuration use `MIN_SCORE=0.35`, `FRUSTRATION_THRESHOLD=0.35`, `RETRIEVAL_MODE=hybrid` and `GEMINI_MODEL=gemini-3.5-flash-lite`. Leave `GEMINI_THINKING_BUDGET` unset.

```bash
(cd backend && pip install -r requirements-dev.txt && pytest -q)
(cd frontend && npm ci && npm test && npm run build)
(cd backend && python -m evaluation.run support --embedder hash)
(cd backend && python -m evaluation.run all --embedder real --limit 10 --delay 4.2)
```
Unit tests use scripted answers and a lexical stand-in. The [real evaluation](docs/EVALUATION.md) includes the full retrieval comparison and the 12/12 standalone injection check (95% CI 0.76–1.00). Three HTTP 429s previously distorted the combined run. The evaluator now reports incomplete responses separately.

## Repository layout
```
backend/    app/ (api, rag, support, security, ratelimit, models...), migrations/, tests/, evaluation/, scripts/
frontend/   src/ (components, lib)
sample_docs/  demo knowledge base (fictional retailer, including a multi-page PDF)
docs/       architecture, RAG notes, evaluation, security, deployment, demo plan, resume text,
            interview prep, decisions, bug log, build log, project state
Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```

## Documentation
| | |
|---|---|
| [`PROJECT_STATE.md`](docs/PROJECT_STATE.md) | What exists, what is verified vs not, limitations |
| [`EVALUATION.md`](docs/EVALUATION.md) | Measured results, confidence intervals and reproduction |
| [`SECURITY.md`](docs/SECURITY.md) | Controls, dependency-audit triage, known gaps |
| [`DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Docker, configuration, hosting |
| [`01-architecture.md`](docs/01-architecture.md), [`02-rag-fundamentals.md`](docs/02-rag-fundamentals.md), [`03-backend-and-frontend.md`](docs/03-backend-and-frontend.md) | Learning notes tied to the code |
| [`INTERVIEW_PREP.md`](docs/INTERVIEW_PREP.md), [`DEMO_PLAN.md`](docs/DEMO_PLAN.md), [`RESUME.md`](docs/RESUME.md) | Interview, demo and resume material |
| [`DECISIONS.md`](docs/DECISIONS.md), [`BUGS.md`](docs/BUGS.md), [`BUILD_LOG.md`](docs/BUILD_LOG.md) | Why it is built this way, what went wrong, chronology |

## Limitations (summary)
SQLite, embedded Chroma and in-memory rate limits target one instance. The small calibration set cannot predict every deployment. OCR, multi-tenancy, refresh tokens and MFA remain outside this version. See [project state](docs/PROJECT_STATE.md) and [security](docs/SECURITY.md).
