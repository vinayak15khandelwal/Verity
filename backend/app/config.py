"""Application settings, loaded from environment variables / .env (never hardcoded)."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- general ---
    env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173"
    auto_migrate: bool = True  # run `alembic upgrade head` at startup

    # --- storage ---
    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'verity.db'}"
    chroma_path: str = str(BACKEND_DIR / "data" / "chroma")

    # --- authentication (Part 2) ---
    # Signing key for JWTs. Required outside development; in development an ephemeral key is generated
    # at startup (tokens then stop working after a restart).
    jwt_secret: str = ""
    jwt_expire_minutes: int = Field(60, ge=1)
    allow_registration: bool = True
    # The first admin is created at startup if this email has no account. Never overwritten afterwards.
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    min_password_length: int = Field(8, ge=6)

    # --- intent / escalation ---
    # Cosine similarity needed for an example-based intent match. UNCALIBRATED; Part 3 tunes it.
    intent_min_score: float = Field(0.72, ge=0.0, le=1.0)
    # Heuristic frustration score (0..1) at which a conversation is escalated to a human.
    frustration_threshold: float = Field(0.6, ge=0.0, le=1.0)
    # Consecutive unanswered (abstained) questions that trigger an escalation offer.
    unanswered_escalation_after: int = Field(2, ge=1)

    # --- answer cache ---
    cache_enabled: bool = True
    cache_ttl_hours: int = Field(24, ge=1)

    # --- uploads ---
    max_upload_mb: int = 20
    allowed_extensions: tuple[str, ...] = (".pdf", ".txt", ".md")

    # --- embeddings ---
    # "sentence-transformers" is the real provider. "hash" is a deterministic
    # lexical stand-in used ONLY for tests / offline smoke runs.
    embedding_provider: Literal["sentence-transformers", "hash"] = "sentence-transformers"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # --- chunking ---
    chunk_size: int = Field(800, ge=100)  # characters (~200 tokens for English)
    chunk_overlap: int = Field(120, ge=0)

    # --- retrieval ---
    top_k: int = Field(5, ge=1, le=20)
    # Minimum cosine similarity for a chunk to count as relevant. This default is an
    # UNCALIBRATED starting point for MiniLM; Part 3 tunes it against an eval set.
    min_score: float = Field(0.30, ge=0.0, le=1.0)

    # --- conversation ---
    history_messages: int = Field(6, ge=0)  # sliding window (user+assistant messages)
    max_question_chars: int = Field(2000, ge=10)

    # --- LLM ---
    llm_provider: Literal["gemini", "openai"] = "gemini"
    llm_temperature: float = 0.0
    llm_max_output_tokens: int = 1024
    llm_timeout_s: float = 60.0
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_thinking_budget: int | None = None  # 0 disables thinking on 2.5 Flash models
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str | None = None  # any OpenAI-compatible endpoint

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
