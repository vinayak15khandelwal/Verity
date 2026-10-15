import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import admin, agent, auth, chat, conversations, documents, feedback, health
from app.config import Settings, get_settings
from app.container import build_container
from app.errors import VerityError
from app.logging_config import configure_logging
from app.rag.embeddings import Embedder
from app.rag.llm import LLMClient

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, *, embedder: Embedder | None = None,
               llm: LLMClient | None = None) -> FastAPI:
    """App factory. `embedder` / `llm` overrides exist so tests can inject doubles."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging(settings.log_level)
        app.state.container = build_container(settings, embedder, llm)
        logger.info("Verity started (env=%s, embedder=%s, llm=%s)", settings.env,
                    app.state.container.embedder.name, settings.llm_provider)
        yield
        app.state.container.engine.dispose()

    app = FastAPI(title="Verity API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_methods=["*"],
                       allow_headers=["*"])

    @app.exception_handler(VerityError)
    async def _domain_error(_: Request, exc: VerityError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code, "message": exc.message}})

    for r in (health.router, auth.router, documents.router, chat.router, conversations.router, feedback.router,
              agent.router, admin.router):
        app.include_router(r, prefix="/api")
    return app


app = create_app()  # `uvicorn app.main:app` (components are built lazily in lifespan)
