"""OFFLINE SMOKE SERVER - NOT A REAL AI.

Runs the real application stack (SQLite + Alembic, Chroma, PyMuPDF, SSE, API) but replaces the two
components that need network/model downloads:
  * embeddings -> HashEmbedder (lexical word-overlap, not semantic)
  * LLM        -> ExtractiveStubLLM (quotes the top retrieved passage; does no reasoning)
It exists to verify wiring (frontend <-> API <-> pipeline <-> storage). Never use it to judge answer quality.

    EMBEDDING_PROVIDER=hash MIN_SCORE=0.2 JWT_SECRET=dev-secret-dev-secret-dev-secret-0123 \
        BOOTSTRAP_ADMIN_EMAIL=admin@example.com BOOTSTRAP_ADMIN_PASSWORD=dev-admin-pass-1 RATE_LIMIT_AUTH_PER_MIN=50 \
        python -m uvicorn --app-dir . scripts.smoke_server:app --port 8000
"""
import re
import time
from collections.abc import Iterator

from app.config import get_settings
from app.main import create_app
from app.rag import prompts
from app.rag.embeddings import HashEmbedder
from app.rag.llm import ChatMessage


class ExtractiveStubLLM:
    def generate(self, system: str, messages: list[ChatMessage]) -> str:
        if system == prompts.REWRITE_SYSTEM:  # a faithful no-op "rewrite"
            m = re.search(r"Latest message: (.*)", messages[-1].content)
            return m.group(1) if m else messages[-1].content
        return "".join(self.stream(system, messages))

    def stream(self, system: str, messages: list[ChatMessage]) -> Iterator[str]:
        m = re.search(r'<document id="1"[^>]*>\n(.*?)\n</document>', messages[-1].content, re.S)
        passage = (m.group(1) if m else "").strip().replace("\n", " ")
        sentence = re.split(r"(?<=[.!?])\s", passage)[0][:300]
        for word in (f"[stub] {sentence} [1]").split(" "):
            time.sleep(0.05)  # visible, incremental delivery
            yield word + " "


app = create_app(get_settings(), embedder=HashEmbedder(), llm=ExtractiveStubLLM())
