# Verity

An AI support chatbot that answers **only from your documents**, shows the exact passages it used, says "not in your documents" instead of guessing, and hands over to a human agent when it should.

> **Status: Part 2 of 3 (core AI product + intelligence and workflows).** See [`docs/PROJECT_STATE.md`](docs/PROJECT_STATE.md) for what is built, what is verified, and what is not.

## What it does
- Upload PDF / TXT / Markdown; they are parsed, chunked, embedded (MiniLM) and indexed in ChromaDB.
- Ask questions in a streaming chat. Answers carry `[n]` citations; click one to see the source passage, file, page and similarity score.
- Follow-up questions work (history window + query rewriting).
- If the library doesn't cover the question, Verity abstains rather than inventing an answer.
- Accounts with roles (customer, agent, admin). Conversations are private to their owner.
- Detects greetings/thanks, requests for a human and clearly frustrated customers; offers a human after repeated unanswered questions. Escalated conversations go to an **agent inbox**, where agents reply and resolve; the customer sees replies in the chat.
- Customers rate answers (helpful / not helpful). Admins get a **dashboard** (answered vs not-in-documents, escalations, feedback, knowledge-base gaps) and manage documents and users.
- Repeated first questions are served from an exact-match cache that is invalidated automatically when documents or settings change.

## Stack
FastAPI · SQLAlchemy 2 + Alembic (SQLite) · ChromaDB · sentence-transformers (all-MiniLM-L6-v2) · PyMuPDF · Gemini or any OpenAI-compatible LLM · React 19 + TypeScript + Vite.

## Setup
Prerequisites: **Python 3.11 or 3.12** (recommended; developed on 3.12) and **Node 20+**. The first backend start downloads the MiniLM model (~90 MB) and installs PyTorch, so allow a few minutes.

```bash
# 1. Configuration
cp .env.example backend/.env        # Windows: copy .env.example backend\.env
# edit backend/.env: set GEMINI_API_KEY (https://aistudio.google.com/apikey), JWT_SECRET, and the BOOTSTRAP_ADMIN_* values

# 2. Backend
cd backend
python -m venv .venv
. .venv/bin/activate                # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000     # migrations run automatically

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173 (proxies /api to :8000)
```

Then sign in with the `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` you set, open **Library**, upload the files in [`sample_docs/`](sample_docs/), and ask e.g. *"How long do I have to return a tent I've slept in?"* or *"How do I reset my password?"*. To try the roles: register a second account in a private window (customer), promote another account to *agent* from **Dashboard → Users**, then ask the bot *"I want to talk to a human"* and answer from the **Agent inbox**. API docs: http://localhost:8000/docs.

## Tests
```bash
cd backend && pip install -r requirements-dev.txt && pytest -q     # 127 tests
cd frontend && npm test && npm run build                           # 16 tests + typecheck/build
```
Backend tests need no API keys or model downloads (they use a scripted LLM double and a lexical test embedder). An offline end-to-end smoke harness lives in `backend/scripts/` (`smoke_server.py`, `e2e_smoke.py`).

## Repository layout
```
backend/   app/ (api, rag, models, config…), migrations/, tests/, scripts/
frontend/  src/ (components, lib)
sample_docs/  demo knowledge base (fictional retailer; one multi-page PDF)
docs/      architecture, RAG notes, interview prep, decisions, build log, bugs, project state
```

## Known limitations (Part 1)
No evaluation scores yet (RAG quality, intent and frustration accuracy are unmeasured); similarity, intent and frustration thresholds are uncalibrated; no rate limiting or login lockout; agent replies use polling; real-model behaviour and the UI in a real browser were not executed in the build environment. Details in [`docs/PROJECT_STATE.md`](docs/PROJECT_STATE.md).
