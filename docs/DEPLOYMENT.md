# Deployment

**Status of this guide:** the Docker image and CI workflow were written but **could not be built in the authoring environment (no Docker daemon)**. What *was* verified: every file the Dockerfile copies exists, the YAML parses, and the application ran as a single process in production mode serving the built frontend (strict headers, SPA fallback, traversal safety, demo seeding, refusal to start without `JWT_SECRET`). Treat the first `docker build` as the real test and expect to fix small things.

## Topology
One container: FastAPI serves both `/api/*` and the built React app (one origin, no CORS). Data lives in `/data` (SQLite database + Chroma vector index), mounted as a volume. SQLite and embedded Chroma mean **one instance only**: do not scale horizontally.

## Configuration (environment variables; see `.env.example`)
| Variable | Required | Notes |
|---|---|---|
| `GEMINI_API_KEY` (or `LLM_PROVIDER=openai` + `OPENAI_API_KEY`) | for chat | the app starts without it and reports `degraded` |
| `JWT_SECRET` | yes in production | 32+ characters; `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` | first start | creates the first admin if the email has no account; never overwrites |
| `ENV=production` | set by the image | enables HSTS and the secret checks |
| `SEED_SAMPLE_DOCS=true` | demos | indexes `sample_docs/` when the library is empty |
| `ALLOW_REGISTRATION` | optional | `false` to stop public sign-ups |
| `TRUST_PROXY_HEADERS` | behind a proxy | `true` only when a proxy you control sets `X-Forwarded-For` |
| `RETRIEVAL_MODE`, `RERANKER`, `MIN_SCORE`, ... | optional | set from your evaluation results |

## Run locally with Docker
```bash
cp .env.example backend/.env      # fill in GEMINI_API_KEY, JWT_SECRET, BOOTSTRAP_ADMIN_*
docker compose up --build         # http://localhost:8000
```
The first build downloads PyTorch (CPU) and bakes the MiniLM model into the image, so it is slow and large; later builds use the layer cache.

## Hosting options (check each platform's current limits before choosing)
- **Needs roughly 1 GB or more of RAM** because PyTorch and the embedding model are loaded in-process. Tiers with 512 MB are likely too small.
- **Hugging Face Spaces (Docker SDK):** a free CPU option for demos. Add the Space README front matter (`sdk: docker`, `app_port: 7860`), set `PORT=7860`, and store `GEMINI_API_KEY`, `JWT_SECRET` and the admin credentials as Space secrets. Free-tier disk is typically **ephemeral**: users and uploads are lost on restart, which is why `SEED_SAMPLE_DOCS=true` exists. Fine for a demo, not for real data.
- **Render / Railway / Fly.io / a VM:** deploy the same image, mount a persistent volume at `/data`, set the variables above, and point the health check at `/api/health`.

## Operating notes
- Health: `GET /api/health` returns `ok` or `degraded` (no LLM key), vector count and document count.
- Logs are structured one-liners including per-stage timings (`timings conv=... {'retrieval_ms':..., 'generation_ms':...}`).
- Backups: copy the `/data` volume (SQLite + vectors). The vector index is rebuildable from SQLite via `POST /api/documents/reindex` (admin).
- Upgrading: migrations run automatically at startup (`AUTO_MIGRATE=true`); migration 0002/0003 were tested on a database holding earlier data.
- Changing the embedding model: switch `EMBEDDING_MODEL`, restart, then call reindex. Vectors of different models are kept in separate collections.

## CI (`.github/workflows/ci.yml`, not executed here)
Backend tests (heavy PyTorch install skipped, since tests use the lexical test embedder), frontend typecheck/tests/build, an informational dependency audit, and a `docker build` job.
