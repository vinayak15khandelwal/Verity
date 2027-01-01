import asyncio

import pymupdf
from fastapi.testclient import TestClient

from app.headers import SecurityHeadersMiddleware
from app.main import create_app
from app.ratelimit import LoginGuard, SlidingWindowLimiter
from app.rag.embeddings import HashEmbedder
from tests.conftest import ADMIN, ADMIN_EMAIL, ADMIN_PASSWORD, REFUND_Q, FakeLLM, bearer, login_token, make_agent, register
from tests.test_parsing import make_pdf


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def app_with(settings, llm=None, **update):
    return create_app(settings.model_copy(update=update), embedder=HashEmbedder(), llm=llm or FakeLLM())


# ---------- limiter / lockout units ----------
def test_sliding_window_allows_limit_then_blocks_and_recovers():
    clock = Clock()
    lim = SlidingWindowLimiter(clock)
    assert [lim.hit("k", 3, 60) for _ in range(3)] == [None, None, None]
    wait = lim.hit("k", 3, 60)
    assert wait is not None and 1 <= wait <= 60
    assert lim.hit("other-key", 3, 60) is None, "keys are independent"
    clock.t += 61
    assert lim.hit("k", 3, 60) is None
    lim.prune()


def test_window_slides_instead_of_resetting_all_at_once():
    clock = Clock()
    lim = SlidingWindowLimiter(clock)
    lim.hit("k", 2, 60)
    clock.t += 30
    lim.hit("k", 2, 60)
    assert lim.hit("k", 2, 60) is not None
    clock.t += 31  # the first hit (t=0) has aged out, the second (t=30) has not
    assert lim.hit("k", 2, 60) is None and lim.hit("k", 2, 60) is not None


def test_login_guard_locks_after_max_failures_then_expires_and_resets_on_success():
    clock = Clock()
    guard = LoginGuard(3, 900, clock)
    for _ in range(2):
        guard.record_failure("a|1")
    assert guard.retry_after("a|1") is None
    guard.record_failure("a|1")
    assert 1 <= guard.retry_after("a|1") <= 900 and guard.retry_after("b|1") is None
    clock.t += 901
    assert guard.retry_after("a|1") is None
    guard.record_failure("a|1"); guard.record_success("a|1")
    assert guard.retry_after("a|1") is None and guard._failures.get("a|1") is None


# ---------- over HTTP ----------
def test_login_is_rate_limited_per_ip_with_retry_after(settings):
    with TestClient(app_with(settings, rate_limit_auth_per_min=3)) as c:
        codes = [c.post("/api/auth/login", json={"email": f"nobody{i}@example.com", "password": "wrong-password"}).status_code for i in range(5)]
        assert codes == [401, 401, 401, 429, 429]
        r = c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
        assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited" and int(r.headers["Retry-After"]) >= 1


def test_account_lockout_blocks_even_the_correct_password_but_only_for_that_email_and_ip(settings):
    with TestClient(app_with(settings, login_max_failures=3, trust_proxy_headers=True)) as c:
        attempt = lambda pw, ip="1.1.1.1", email=ADMIN_EMAIL: c.post(  # noqa: E731
            "/api/auth/login", json={"email": email, "password": pw}, headers={"X-Forwarded-For": ip})
        assert [attempt("wrong-password-1").status_code for _ in range(3)] == [401, 401, 401]
        locked = attempt(ADMIN_PASSWORD)
        assert locked.status_code == 429 and "Retry-After" in locked.headers
        assert attempt(ADMIN_PASSWORD, ip="2.2.2.2").status_code == 200, "a stranger's failures must not lock the real user out elsewhere"
        assert attempt("pw-whatever-123", email="someone-else@example.com").status_code == 401


def test_successful_login_clears_earlier_failures(settings):
    with TestClient(app_with(settings, login_max_failures=3)) as c:
        for _ in range(2):
            c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "wrong-password-1"})
        assert c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).status_code == 200
        for _ in range(2):
            assert c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "wrong-password-1"}).status_code == 401


def test_forwarded_header_is_ignored_unless_proxy_is_trusted(settings):
    with TestClient(app_with(settings, rate_limit_auth_per_min=2)) as c:  # trust_proxy_headers defaults to False
        codes = [c.post("/api/auth/login", json={"email": "x@example.com", "password": "wrong-password-1"},
                        headers={"X-Forwarded-For": f"9.9.9.{i}"}).status_code for i in range(3)]
        assert codes == [401, 401, 429], "spoofing X-Forwarded-For must not dodge the limit"


def test_chat_is_limited_per_user_not_globally(settings):
    with TestClient(app_with(settings, rate_limit_chat_per_min=2)) as c:
        a = bearer(register(c, "a@example.com")["access_token"])
        b = bearer(register(c, "b@example.com")["access_token"])
        codes = [c.post("/api/chat", json={"message": "hello"}, headers=a).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        assert c.post("/api/chat", json={"message": "hello"}, headers=b).status_code == 200
        assert c.post("/api/chat/stream", json={"message": "hello"}, headers=a).status_code == 429


def test_upload_is_limited_and_limits_can_be_switched_off(settings):
    with TestClient(app_with(settings, rate_limit_upload_per_min=2)) as c:
        admin = bearer(login_token(c, ADMIN_EMAIL, ADMIN_PASSWORD))
        up = lambda i: c.post("/api/documents", headers=admin, files={"file": (f"d{i}.txt", f"document number {i}".encode(), "text/plain")})  # noqa: E731
        assert [up(i).status_code for i in range(3)] == [202, 202, 429]
    with TestClient(app_with(settings, rate_limit_auth_per_min=1, rate_limit_enabled=False)) as c:
        assert all(c.post("/api/auth/login", json={"email": "n@example.com", "password": "wrong-password-1"}).status_code == 401 for _ in range(4))


# ---------- headers ----------
def test_security_headers_on_api_and_streaming_responses(loaded):
    for r in (loaded.get("/api/health"), loaded.post("/api/chat/stream", json={"message": REFUND_Q})):
        h = r.headers
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY" and h["referrer-policy"] == "no-referrer"
        assert "default-src 'self'" in h["content-security-policy"] and "frame-ancestors 'none'" in h["content-security-policy"]
        assert "strict-transport-security" not in h  # only added in production
    assert "content-security-policy" not in loaded.get("/docs").headers, "interactive docs need CDN assets"


def test_hsts_is_added_only_when_enabled():
    async def run(hsts):
        sent = []

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        async def send(msg):
            sent.append(msg)

        await SecurityHeadersMiddleware(app, hsts=hsts)({"type": "http", "path": "/x"}, None, send)
        return {k for k, _ in sent[0]["headers"]}

    assert b"strict-transport-security" in asyncio.run(run(True)) and b"strict-transport-security" not in asyncio.run(run(False))


# ---------- PDF page cap ----------
def test_pdf_over_the_page_limit_is_rejected_with_a_reason(settings):
    with TestClient(app_with(settings, max_pdf_pages=2)) as c:
        admin = bearer(login_token(c, ADMIN_EMAIL, ADMIN_PASSWORD))
        r = c.post("/api/documents", headers=admin, files={"file": ("long.pdf", make_pdf(["one", "two", "three"]), "application/pdf")})
        doc = c.get(f"/api/documents/{r.json()['id']}", headers=admin).json()
        assert doc["status"] == "failed" and "3 pages" in doc["error"] and "limit is 2" in doc["error"]
        ok = c.post("/api/documents", headers=admin, files={"file": ("ok.pdf", make_pdf(["one", "two"]), "application/pdf")})
        assert c.get(f"/api/documents/{ok.json()['id']}", headers=admin).json()["status"] == "ready"
    assert pymupdf  # (imported for the helper module)


# ---------- single-container SPA serving ----------
def test_spa_is_served_with_fallback_but_api_and_traversal_are_safe(settings, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>Verity SPA</title>")
    (dist / "assets" / "app.js").write_text("console.log('hi')")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("TOP SECRET")
    with TestClient(app_with(settings, frontend_dist=str(dist))) as c:
        assert "Verity SPA" in c.get("/").text and "Verity SPA" in c.get("/c/abc123").text and "Verity SPA" in c.get("/dashboard").text
        assert c.get("/assets/app.js").text == "console.log('hi')" and c.get("/favicon.svg").text == "<svg/>"
        nope = c.get("/api/does-not-exist")
        assert nope.status_code == 404 and nope.json()["error"]["code"] == "not_found"
        assert c.get("/api/health").status_code == 200
        for attack in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/../../secret.txt"):
            assert "TOP SECRET" not in c.get(attack).text, attack


def test_without_a_dist_folder_the_api_has_no_catch_all(settings):
    with TestClient(app_with(settings)) as c:
        assert c.get("/").status_code == 404


# ---------- demo seeding ----------
def test_sample_documents_are_seeded_once_when_enabled(settings, tmp_path):
    folder = tmp_path / "samples"
    folder.mkdir()
    (folder / "returns.txt").write_text("Refunds are processed within 7 business days after we receive the item.")
    (folder / "shipping.md").write_text("# Shipping\nStandard shipping takes 4 to 6 business days.")
    (folder / "ignore.exe").write_bytes(b"MZ")
    s = settings.model_copy(update={"seed_sample_docs": True, "sample_docs_dir": str(folder)})
    for _ in range(2):  # second start must not duplicate anything
        with TestClient(create_app(s, embedder=HashEmbedder(), llm=FakeLLM())) as c:
            admin = bearer(login_token(c, ADMIN_EMAIL, ADMIN_PASSWORD))
            docs = c.get("/api/documents", headers=admin).json()
            assert sorted(d["filename"] for d in docs) == ["returns.txt", "shipping.md"] and all(d["status"] == "ready" for d in docs)
    off = settings.model_copy(update={"sample_docs_dir": str(folder)})
    with TestClient(create_app(off.model_copy(update={"database_url": off.database_url + "x", "chroma_path": off.chroma_path + "x"}),
                               embedder=HashEmbedder(), llm=FakeLLM())) as c:
        assert c.get("/api/documents", headers=bearer(login_token(c, ADMIN_EMAIL, ADMIN_PASSWORD))).json() == []
    assert make_agent and ADMIN  # (shared helpers imported for parity with other modules)
