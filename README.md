# Verity

**An AI support chatbot that answers only from your documents, shows the exact passage it used, says "not in your documents" instead of guessing, and hands over to a human agent when it should.**

Built end to end: FastAPI, React + TypeScript, ChromaDB, hybrid (dense + BM25) retrieval, SQLAlchemy/Alembic, JWT auth with roles, an agent inbox, an analytics dashboard, an evaluation harness and a hardened, containerised deployment.

> **Honest status.** All features are built and the test suites pass (182 backend, 16 frontend, 38-check live end-to-end run). The real embedding model, the real LLM, the Docker image build, CI and the UI/CSP in a real browser could **not** be run in the authoring environment, so no RAG-quality result exists yet. [`docs/EVALUATION.md`](docs/EVALUATION.md) separates what was measured from what is a ready-to-run command, and [`docs/PROJECT_STATE.md`](docs/PROJECT_STATE.md) has the full verified / not-verified list.

## What it does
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
Prerequisites: **Python 3.11 or 3.12** and **Node 20+**. The first backend start downloads the MiniLM model (about 90 MB) and installs PyTorch.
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

## Run with Docker (written, not build-tested here)
```bash
cp .env.example backend/.env && docker compose up --build      # http://localhost:8000
```
See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for configuration, hosting notes and what is unverified.

## Tests and evaluation
```bash
cd backend && pip install -r requirements-dev.txt && pytest -q          # 182 tests, no API keys or model downloads needed
cd frontend && npm test && npm run build                                # 16 tests + typecheck + production build
cd backend && python -m evaluation.run support --embedder hash          # runnable anywhere
cd backend && python -m evaluation.run all --embedder real              # needs the MiniLM model and an LLM key
```
Backend tests use a lexical test embedder and a scripted LLM double, so they verify wiring and logic, not answer quality. The evaluation harness ([`docs/EVALUATION.md`](docs/EVALUATION.md)) is what measures quality; a stand-in run prints an explicit warning.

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
| [`EVALUATION.md`](docs/EVALUATION.md) | Methodology, the few real measurements, how to run the rest |
| [`SECURITY.md`](docs/SECURITY.md) | Controls, dependency-audit triage, known gaps |
| [`DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Docker, configuration, hosting |
| [`01-architecture.md`](docs/01-architecture.md), [`02-rag-fundamentals.md`](docs/02-rag-fundamentals.md), [`03-backend-and-frontend.md`](docs/03-backend-and-frontend.md) | Learning notes tied to the code |
| [`INTERVIEW_PREP.md`](docs/INTERVIEW_PREP.md), [`DEMO_PLAN.md`](docs/DEMO_PLAN.md), [`RESUME.md`](docs/RESUME.md) | Interview, demo and resume material |
| [`DECISIONS.md`](docs/DECISIONS.md), [`BUGS.md`](docs/BUGS.md), [`BUILD_LOG.md`](docs/BUILD_LOG.md) | Why it is built this way, what went wrong, chronology |

## Limitations (summary)
Single-instance (SQLite + embedded Chroma); rate limits are per process; no refresh tokens, password reset or MFA; no OCR; defaults for retrieval mode and thresholds are uncalibrated until you run the evaluation on your documents; the Docker image, CI and browser behaviour are untested here. Full lists: [`docs/PROJECT_STATE.md`](docs/PROJECT_STATE.md), [`docs/SECURITY.md`](docs/SECURITY.md).
