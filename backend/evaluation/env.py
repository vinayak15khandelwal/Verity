"""Builds a throwaway, fully isolated Verity instance (temp SQLite + temp Chroma) and indexes the evaluation corpus
through the REAL ingestion pipeline, so evaluation measures the same code paths production uses."""
import tempfile
from pathlib import Path

from app.config import Settings
from app.container import Container, build_container
from app.models import User
from app.rag.embeddings import HashEmbedder
from app.rag.llm import LLMClient
from app.security import hash_password
from evaluation.datasets import corpus_files


def build_env(*, embedder_kind: str = "hash", llm: LLMClient | None = None, distractors: bool = True,
              overrides: dict | None = None, tmp: Path | None = None) -> Container:
    tmp = tmp or Path(tempfile.mkdtemp(prefix="verity-eval-"))
    base = dict(_env_file=None if embedder_kind == "hash" else ".env", env="test", auto_migrate=False,
                database_url=f"sqlite:///{tmp / 'eval.db'}", chroma_path=str(tmp / "chroma"),
                jwt_secret="eval-" + "x" * 40, cache_enabled=False,  # a cache would let one question answer another run
                rate_limit_enabled=False, embedding_provider="hash" if embedder_kind == "hash" else "sentence-transformers")
    base.update(overrides or {})
    settings = Settings(**base)
    container = build_container(settings, embedder=HashEmbedder() if embedder_kind == "hash" else None, llm=llm)
    for path in corpus_files(distractors):
        data = path.read_bytes()
        with container.session_factory() as db:
            doc = container.ingestion.register(db, path.name, "", data)
        container.ingestion.process(doc.id, data)
    return container


def make_user(container: Container, email: str = "eval@example.com") -> User:
    with container.session_factory() as db:
        user = User(email=email, password_hash=hash_password("not-used-in-eval"), role="user")
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
