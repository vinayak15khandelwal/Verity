# Security notes

## What is protected, from whom
Customer conversations (private to their owner), the document library and user accounts, from anonymous visitors, other customers, and hostile text arriving through chat messages or uploaded documents. The LLM API key is a server-side secret.

## Controls implemented (each has automated tests unless stated)
| Area | Control |
|---|---|
| Passwords | Argon2id hashes; never logged or returned; minimum length; dummy hash on unknown emails so login timing does not reveal whether an account exists |
| Sessions | Signed JWT (HS256, algorithm pinned, `exp` and `sub` required), 60-minute expiry; role and `is_active` re-read from the database on every request, so demotion and deactivation are immediate |
| Authorization | Role dependencies on every route (user / agent / admin); conversations scoped by owner in SQL; foreign conversations return the same 404 as missing ones; admins cannot demote or deactivate themselves; self-registration always yields `user` |
| Brute force | Per-IP rate limit on login/register; lockout after 5 failures per (email, IP) for 15 minutes, which also refuses the correct password during the lockout; a successful login clears the counter |
| Abuse | Per-user chat limit (20/min) and per-admin upload limit; `429` with `Retry-After` |
| Proxy headers | `X-Forwarded-For` is ignored unless `TRUST_PROXY_HEADERS=true` (otherwise a client could spoof an address to dodge limits) |
| Uploads | Extension allow-list, size cap read incrementally, filename sanitised against path traversal, duplicate detection, PDF page cap, parsing failures contained |
| Browser | CSP (same-origin only, no framing), `nosniff`, `X-Frame-Options: DENY`, no-referrer, HSTS in production; answers rendered as data, never as HTML |
| SPA serving | Static files resolved against the dist directory; traversal attempts return the app shell, never files outside it |
| Prompt injection | System prompt never contains user content; documents delimited and declared data; chunk text cannot forge the delimiters; regex flag is logging-only; the model has no tools or write access |
| Secrets | Only from environment/`.env`; production refuses to start without a 32+ character `JWT_SECRET`; tests scrub exported API keys so they can never reach a real API |
| Errors | Provider exceptions mapped to safe messages; no stack traces or keys to clients |
| Hallucinated figures | Answers containing numbers absent from the sources get a visible caution |

Mutation spot-checks (deliberately breaking a control and confirming a test fails) were run for: cache invalidation, ownership checks, JWT signature verification, rate-limit boundary, lockout reset, SPA path confinement, security headers, grounding, and keyword fusion. One mutant initially survived (keyword fusion); the resulting gap in the test suite was fixed.

## Dependency audit (run at build time)
- `npm audit`: 0 vulnerabilities.
- `pip-audit` on the pinned Python set (excluding the PyTorch stack, which it could not cover): advisories in two packages, **no fixed versions published at the time**:
  - `chromadb 1.5.9`, four distinct advisories (CVE-2026-45829, -45830, -45831, -45833). All describe Chroma's **HTTP server** (REST endpoints, its RBAC provider, server-side `trust_remote_code`). Verity uses Chroma only as an **embedded in-process library** and never runs or exposes its server, so by the advisory text these paths are not reachable in this configuration.
  - `orjson 3.13.0`, four advisories (memory-safety issues in `dumps`/`loads` on attacker-controlled data), a transitive dependency of Chroma. The only data Verity hands to Chroma is server-generated IDs, float vectors and internal document IDs, not user text.
  - This is a triage **assessment from advisory text**, not a guarantee. Re-run `pip-audit` periodically (the CI `audit` job does, informationally), upgrade when fixes appear, and never expose the Chroma server port.

## Known gaps (do not claim otherwise)
- Rate limits and lockout are **in memory, per process**: with several workers each has its own counters. Redis is the upgrade.
- No token revocation list or refresh tokens; the token lives in `sessionStorage` (readable by JavaScript if an XSS bug existed).
- No password reset or email verification; no MFA.
- The CSP and the production build have **not been exercised in a real browser**.
- No malware/content scanning of uploads; no OCR.
- Prompt-injection resilience against a real model is **unmeasured** (harness ready: `evaluation.run injection`).
- Logs contain question text (useful for debugging, a privacy consideration); there is no audit log of admin actions.
- TLS termination is the hosting platform's job; the app only adds HSTS.
- No penetration test; no load test.
