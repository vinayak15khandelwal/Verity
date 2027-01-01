"""Composition root: builds every long-lived component once and wires them together."""
import logging
import secrets
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import BACKEND_DIR, Settings
from app.db import Base, make_engine, make_session_factory
from app.errors import ConflictError, LLMError, ValidationFailed
from app.models import Document, User
from app.rag.cache import AnswerCache
from app.rag.embeddings import Embedder, build_embedder
from app.rag.ingestion import IngestionService
from app.rag.llm import LLMClient, UnconfiguredLLM, build_llm
from app.rag.pipeline import ChatService
from app.rag.lexical import LexicalIndexManager
from app.rag.rerank import CrossEncoderReranker
from app.rag.retrieval import Retriever
from app.ratelimit import LoginGuard, SlidingWindowLimiter
from app.rag.vectorstore import ChromaVectorStore, collection_name_for
from app.security import hash_password, normalize_email, validate_password
from app.support.intents import IntentClassifier

logger = logging.getLogger(__name__)


@dataclass
class Container:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    embedder: Embedder
    store: ChromaVectorStore
    ingestion: IngestionService
    chat: ChatService
    llm_configured: bool
    jwt_secret: str
    limiter: SlidingWindowLimiter
    login_guard: LoginGuard


def run_migrations(database_url: str) -> None:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def _resolve_jwt_secret(settings: Settings) -> str:
    if settings.jwt_secret:
        if settings.env == "production" and len(settings.jwt_secret) < 32:
            raise RuntimeError("JWT_SECRET must be at least 32 characters in production.")
        return settings.jwt_secret
    if settings.env == "production":
        raise RuntimeError("JWT_SECRET is required in production.")
    logger.warning("JWT_SECRET is not set: using an ephemeral key. Sessions will not survive a restart.")
    return secrets.token_urlsafe(48)


def _ensure_bootstrap_admin(factory: sessionmaker[Session], settings: Settings) -> None:
    """Create the first admin from env vars. Never modifies an existing account."""
    if not settings.bootstrap_admin_email:
        return
    email = normalize_email(settings.bootstrap_admin_email)
    validate_password(settings.bootstrap_admin_password, settings.min_password_length)
    with factory() as db:
        if db.query(User).filter(User.email == email).first() is None:
            db.add(User(email=email, password_hash=hash_password(settings.bootstrap_admin_password), role="admin"))
            db.commit()
            logger.info("Bootstrap admin created: %s", email)


def _seed_sample_docs(settings: Settings, factory: sessionmaker[Session], ingestion: IngestionService) -> None:
    """Demo convenience: index the sample documents when the library is empty (idempotent; ephemeral hosts lose data)."""
    if not settings.seed_sample_docs or not settings.sample_docs_dir:
        return
    folder = Path(settings.sample_docs_dir)
    with factory() as db:
        if db.query(Document).first() is not None or not folder.is_dir():
            return
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in settings.allowed_extensions:
            continue
        data = path.read_bytes()
        try:
            with factory() as db:
                doc = ingestion.register(db, path.name, "", data)
            ingestion.process(doc.id, data)
        except (ConflictError, ValidationFailed) as exc:
            logger.warning("skipping sample doc %s: %s", path.name, exc.message)
    logger.info("Seeded sample documents from %s", folder)


def build_container(settings: Settings, embedder: Embedder | None = None, llm: LLMClient | None = None) -> Container:
    if settings.database_url.startswith("sqlite:///") and ":memory:" not in settings.database_url:
        Path(settings.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    Path(settings.chroma_path).mkdir(parents=True, exist_ok=True)

    if settings.auto_migrate:
        run_migrations(settings.database_url)
    engine = make_engine(settings.database_url)
    if not settings.auto_migrate and settings.env == "test":
        Base.metadata.create_all(engine)
    factory = make_session_factory(engine)

    embedder = embedder or build_embedder(settings.embedding_provider, settings.embedding_model)
    store = ChromaVectorStore(settings.chroma_path, collection_name_for(embedder.name))

    llm_configured = True
    if llm is None:
        try:
            llm = build_llm(settings)
        except LLMError as exc:
            logger.warning("LLM not configured: %s Chat will return errors until it is set.", exc.message)
            llm, llm_configured = UnconfiguredLLM(exc.message), False

    reranker = CrossEncoderReranker(settings.reranker_model) if settings.reranker == "cross-encoder" else None
    retriever = Retriever(embedder, store, settings, LexicalIndexManager(), reranker)
    chat = ChatService(settings, factory, retriever, llm, IntentClassifier(embedder, settings.intent_min_score),
                       AnswerCache(settings))
    _ensure_bootstrap_admin(factory, settings)
    ingestion = IngestionService(settings, factory, embedder, store)
    _seed_sample_docs(settings, factory, ingestion)
    return Container(settings, engine, factory, embedder, store, ingestion, chat, llm_configured, _resolve_jwt_secret(settings),
                     SlidingWindowLimiter(), LoginGuard(settings.login_max_failures, settings.login_lockout_minutes * 60))
