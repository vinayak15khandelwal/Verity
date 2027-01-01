import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.rag import prompts
from app.rag.embeddings import HashEmbedder
from app.rag.llm import ChatMessage
from app.errors import LLMError

ADMIN_EMAIL, ADMIN_PASSWORD = "admin@example.com", "admin-pass-123"
USER_EMAIL, USER_PASSWORD = "user@example.com", "user-pass-123"
# Filled with the bootstrap admin's bearer token by the `client` fixture. It is a dict (not a string) so the
# Part 1 tests can keep writing `headers=ADMIN`.
ADMIN: dict[str, str] = {}
REFUND_Q = "How many business days until refunds are processed to my original payment method?"

REFUND_DOC = (
    "Refund Policy\n\nCustomers may request a refund within 30 days of purchase. "
    "Refunds are processed to the original payment method within 5 to 7 business days. "
    "Digital downloads that have been accessed are not eligible for a refund.\n\n"
    "To request a refund, open the Orders page and press the Request Refund button."
)
SHIPPING_DOC = (
    "Shipping Information\n\nStandard shipping takes 3 to 5 business days within the United States. "
    "Express shipping delivers in 1 to 2 business days and costs 15 dollars. "
    "International orders ship through our courier partner and take 10 to 14 days."
)


@pytest.fixture(autouse=True)
def _no_real_llm_credentials(monkeypatch):
    """A developer's exported API keys must never reach the test suite (it would call the real API)."""
    for var in ("GEMINI_API_KEY", "OPENAI_API_KEY", "LLM_PROVIDER", "OPENAI_BASE_URL", "JWT_SECRET", "RETRIEVAL_MODE", "RERANKER"):
        monkeypatch.delenv(var, raising=False)


class FakeLLM:
    """Scripted test double for the LLM. It records every call so tests can assert on exactly
    what the pipeline sent (prompt, history, rewrite). It says nothing about answer *quality*."""

    def __init__(self, answer: str = "Refunds go to the original payment method within 5 to 7 business days [1].",
                 rewrite: str | None = None, fail_stream: bool = False, fail_rewrite: bool = False):
        self.answer, self.rewrite = answer, rewrite
        self.fail_stream, self.fail_rewrite = fail_stream, fail_rewrite
        self.calls: list[tuple[str, str, list[ChatMessage]]] = []  # (kind, system, messages)

    def generate(self, system: str, messages: list[ChatMessage]) -> str:
        self.calls.append(("generate", system, messages))
        if system == prompts.REWRITE_SYSTEM:
            if self.fail_rewrite:
                raise LLMError("rewrite boom")
            if self.rewrite:
                return self.rewrite
            latest = [l for l in messages[-1].content.splitlines() if l.startswith('Latest message: ')]
            return latest[0].removeprefix('Latest message: ')  # a faithful no-op rewrite
        return self.answer

    def stream(self, system: str, messages: list[ChatMessage]) -> Iterator[str]:
        self.calls.append(("stream", system, messages))
        if self.fail_stream:
            raise LLMError("The language model is rate-limited right now. Please retry in a moment.")
        words = self.answer.split(" ")
        for i, w in enumerate(words):
            yield w if i == len(words) - 1 else w + " "

    @property
    def stream_calls(self):
        return [c for c in self.calls if c[0] == "stream"]


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(_env_file=None,  # hermetic: never read a developer's real .env
                    env="test", auto_migrate=False, database_url=f"sqlite:///{tmp_path / 'test.db'}",
                    chroma_path=str(tmp_path / "chroma"), jwt_secret="test-secret-" + "x" * 32,
                    bootstrap_admin_email=ADMIN_EMAIL, bootstrap_admin_password=ADMIN_PASSWORD,
                    embedding_provider="hash", chunk_size=400, chunk_overlap=60, top_k=4,
                    min_score=0.25, history_messages=6, max_upload_mb=1,
                    rate_limit_chat_per_min=1000, rate_limit_auth_per_min=1000, rate_limit_upload_per_min=1000)


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


def register(c: TestClient, email: str, password: str = "password-123") -> dict:
    r = c.post("/api/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    return r.json()


def login_token(c: TestClient, email: str, password: str) -> str:
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(settings, llm) -> Iterator[TestClient]:
    """A TestClient signed in as an ordinary user. Admin calls pass `headers=ADMIN` explicitly."""
    with TestClient(create_app(settings, embedder=HashEmbedder(), llm=llm)) as c:
        ADMIN.clear()
        ADMIN.update(bearer(login_token(c, ADMIN_EMAIL, ADMIN_PASSWORD)))
        c.headers.update(bearer(register(c, USER_EMAIL, USER_PASSWORD)["access_token"]))
        yield c


@pytest.fixture
def anon(client) -> TestClient:
    """Same running app, but no credentials."""
    return TestClient(client.app)


def make_agent(client: TestClient, email: str = "agent@example.com") -> dict[str, str]:
    """Register a user, have the admin promote them to agent, and return their auth headers."""
    reg = register(client, email)
    r = client.patch(f"/api/admin/users/{reg['user']['id']}", json={"role": "agent"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    return bearer(reg["access_token"])


def other_user(client: TestClient, email: str = "other@example.com") -> dict[str, str]:
    return bearer(register(client, email)["access_token"])


@pytest.fixture
def loaded(client) -> TestClient:
    """Client with two ready documents already ingested."""
    for name, text in (("refunds.txt", REFUND_DOC), ("shipping.md", SHIPPING_DOC)):
        r = client.post("/api/documents", headers=ADMIN, files={"file": (name, text.encode(), "text/plain")})
        assert r.status_code == 202, r.text
    return client


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((lines["event"], json.loads(lines["data"])))
    return events
