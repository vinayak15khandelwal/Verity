"""End-to-end check against a RUNNING server (see scripts/smoke_server.py). Uses real HTTP + SSE and the
sample documents. Asserts wiring and behaviour; says nothing about answer quality (stub LLM/embedder)."""
import json
import pathlib
import sys
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
B = f"{BASE}/api"
ADMIN_CREDS = {"email": "admin@example.com", "password": "dev-admin-pass-1"}  # must match the smoke server env
DOCS = pathlib.Path(__file__).resolve().parents[2] / "sample_docs"
c = httpx.Client(timeout=30)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {label} {detail}")
    if not cond:
        sys.exit(1)


def stream(msg: str, cid: str | None = None, headers=None):
    t0, events, stamps, kind = time.perf_counter(), [], [], ""
    with c.stream("POST", f"{B}/chat/stream", json={"message": msg, "conversation_id": cid}, headers=headers or U) as r:
        assert r.status_code == 200, r.read()
        for line in r.iter_lines():
            if line.startswith("event:"):
                kind = line[6:].strip()
            elif line.startswith("data:"):
                events.append((kind, json.loads(line[5:])))
                stamps.append((time.perf_counter() - t0) * 1000)
    return events, stamps


check("anonymous requests are rejected", c.get(f"{B}/documents").status_code == 401 and c.post(f"{B}/chat", json={"message": "hi there"}).status_code == 401)
H = bearer(c.post(f"{B}/auth/login", json=ADMIN_CREDS).json()["access_token"])
nonce = int(time.time() * 1000)
reg = c.post(f"{B}/auth/register", json={"email": f"customer{nonce}@example.com", "password": "customer-pass-1"})
check("customer can register", reg.status_code == 201 and reg.json()["user"]["role"] == "user")
U = bearer(reg.json()["access_token"])
check("customer cannot manage documents", c.get(f"{B}/documents", headers=U).status_code == 403)
for p in sorted(DOCS.iterdir()):
    r = c.post(f"{B}/documents", headers=H, files={"file": (p.name, p.read_bytes())})
    check(f"upload {p.name}", r.status_code == 202)
for _ in range(40):
    docs = c.get(f"{B}/documents", headers=H).json()
    if all(d["status"] != "processing" for d in docs):
        break
    time.sleep(0.3)
check("all documents indexed", len(docs) == 5 and all(d["status"] == "ready" for d in docs),
      str({d["filename"]: d["chunk_count"] for d in docs}))
pdf = next(d for d in docs if d["filename"].endswith(".pdf"))
check("PDF page count recorded", pdf["page_count"] == 3)
check("vector count matches chunks", c.get(f"{B}/health").json()["vector_count"] == sum(d["chunk_count"] for d in docs))

ev, st = stream("How long do I have to return a tent that I slept in?")
kinds = [k for k, _ in ev]
tok_times = [s for (k, _), s in zip(ev, st) if k == "token"]
check("SSE protocol order", kinds[0] == "meta" and kinds[-2:] == ["sources", "done"], f"({kinds.count('token')} tokens)")
check("tokens arrive incrementally", len(tok_times) > 3 and tok_times[-1] - tok_times[0] > 100,
      f"first={tok_times[0]:.0f}ms last={tok_times[-1]:.0f}ms")
src = next(d for k, d in ev if k == "sources")["sources"]
check("top source is the returns policy and is cited", src[0]["filename"] == "returns-and-refunds.md" and src[0]["cited"])
cid = ev[0][1]["conversation_id"]
done_first = ev[-1][1]

ev2, _ = stream("what about setup time for the tent?", cid)
done2 = ev2[-1][1]
check("follow-up in same conversation", ev2[0][1]["conversation_id"] == cid and not done2["abstained"])

ev3, _ = stream("Volcano tourism itineraries in Iceland")
check("off-topic question abstains via retrieval gate", ev3[-1][1]["abstained"] and [k for k, _ in ev3] == ["meta", "token", "sources", "done"])

ev4, _ = stream("Trailhead 2P tent setup: poles, grommets, stakes and rainfly assembly")
cited = [s for k, d in ev4 if k == "sources" for s in d["sources"] if s["cited"]]
check("PDF source carries page numbers", bool(cited) and cited[0]["filename"].endswith(".pdf") and cited[0]["page_start"] is not None,
      f"-> {cited[0]['filename']} p.{cited[0]['page_start']}" if cited else "")

conv = c.get(f"{B}/conversations/{cid}", headers=U).json()
check("conversation persisted (2 turns)", [m["role"] for m in conv["messages"]] == ["user", "assistant"] * 2)
check("duplicate upload -> 409", c.post(f"{B}/documents", headers=H, files={"file": ("again.md", (DOCS / "returns-and-refunds.md").read_bytes())}).status_code == 409)
check("unsupported type -> 422", c.post(f"{B}/documents", headers=H, files={"file": ("x.exe", b"abc")}).status_code == 422)
check("empty message -> 422", c.post(f"{B}/chat", json={"message": ""}, headers=U).status_code == 422)

# ---------------- Part 2 ----------------
ev5, _ = stream("How long do I have to return a tent that I slept in?")  # same first question again, new conversation
d5 = ev5[-1][1]
check("repeated first question is served from the answer cache", d5["cached"] is True and not d5["abstained"],
      f"({d5['latency_ms']}ms vs {done_first['latency_ms']}ms first time)")
check("cache hit is much faster than the generated answer", d5["latency_ms"] < done_first["latency_ms"])

evh, _ = stream("I want to talk to a human")
kinds_h = [k for k, _ in evh]
check("asking for a human escalates (no LLM answer)", kinds_h == ["meta", "token", "escalated", "done"] and evh[2][1]["reason"] == "user_requested")
hcid = evh[0][1]["conversation_id"]
ev_silent, _ = stream("hello? anyone there", hcid)
check("bot stays silent after escalation", [k for k, _ in ev_silent] == ["meta", "escalated", "done"])

agent_reg = c.post(f"{B}/auth/register", json={"email": f"agent{nonce}@example.com", "password": "agent-pass-123"}).json()
check("admin promotes a user to agent", c.patch(f"{B}/admin/users/{agent_reg['user']['id']}", json={"role": "agent"}, headers=H).json()["role"] == "agent")
A = bearer(agent_reg["access_token"])
queue = c.get(f"{B}/agent/conversations", headers=A).json()
check("agent queue lists the escalated conversation", any(q["id"] == hcid for q in queue))
check("agent replies", c.post(f"{B}/agent/conversations/{hcid}/reply", json={"content": "Hi, this is a human. How can I help?"}, headers=A).status_code == 201)
roles = [m["role"] for m in c.get(f"{B}/conversations/{hcid}", headers=U).json()["messages"]]
check("customer sees the agent's reply", roles[-1] == "agent", str(roles))
check("agent resolves", c.post(f"{B}/agent/conversations/{hcid}/resolve", headers=A).json()["status"] == "resolved")
check("another customer cannot read this conversation", c.get(f"{B}/conversations/{hcid}", headers=bearer(
    c.post(f"{B}/auth/register", json={"email": f"nosy{nonce}@example.com", "password": "nosy-pass-123"}).json()["access_token"])).status_code == 404)

mid = ev[-1][1]["message_id"]
check("customer rates an answer", c.post(f"{B}/messages/{mid}/feedback", json={"rating": "down", "comment": "e2e"}, headers=U).status_code == 200)
stats = c.get(f"{B}/admin/stats", headers=H).json()
check("dashboard stats reflect the activity", stats["feedback"]["down"] >= 1 and stats["answers"]["cached"] >= 1
      and stats["escalations_by_reason"].get("user_requested", 0) >= 1 and stats["intents"].get("human_request", 0) >= 1,
      f"(abstain_rate={stats['answers']['abstain_rate']}, avg_latency_ms={stats['answers']['avg_latency_ms']})")
check("stats are admin-only", c.get(f"{B}/admin/stats", headers=U).status_code == 403)


# ---------------- Part 3 ----------------
hdrs = c.get(f"{B}/health").headers
check("security headers are set", hdrs.get("x-content-type-options") == "nosniff" and hdrs.get("x-frame-options") == "DENY"
      and "default-src 'self'" in hdrs.get("content-security-policy", ""))
check("done event carries stage timings", {"retrieval_ms", "generation_ms"} <= set(ev[-1][1]["timings"]), str(ev[-1][1]["timings"]))
victim = f"lockout{nonce}@example.com"
codes = [c.post(f"{B}/auth/login", json={"email": victim, "password": "wrong-password-1"}).status_code for _ in range(6)]
locked = c.post(f"{B}/auth/login", json={"email": victim, "password": "wrong-password-1"})
check("repeated failed logins are locked out with Retry-After", codes[:5] == [401] * 5 and locked.status_code == 429
      and int(locked.headers.get("Retry-After", 0)) > 0, f"(statuses {codes}, then {locked.status_code})")

check("delete document removes its vectors",
      c.delete(f"{B}/documents/{pdf['id']}", headers=H).status_code == 204
      and c.get(f"{B}/health").json()["vector_count"] == sum(d["chunk_count"] for d in docs) - pdf["chunk_count"])
print("\nALL END-TO-END CHECKS PASSED")
