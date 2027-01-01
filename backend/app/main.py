import logging
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import admin, agent, auth, chat, conversations, documents, feedback, health, topics
from app.config import Settings, get_settings
from app.container import build_container
from app.errors import NotFoundError, RateLimited, VerityError
from app.headers import SecurityHeadersMiddleware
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

    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.env == "production")

    @app.exception_handler(VerityError)
    async def _domain_error(_: Request, exc: VerityError) -> JSONResponse:
        headers = {"Retry-After": str(exc.retry_after)} if isinstance(exc, RateLimited) else None
        return JSONResponse(status_code=exc.status_code, headers=headers,
                            content={"error": {"code": exc.code, "message": exc.message}})

    for r in (health.router, topics.router, auth.router, documents.router, chat.router, conversations.router, feedback.router,
              agent.router, admin.router):
        app.include_router(r, prefix="/api")

    dist = Path(settings.frontend_dist) if settings.frontend_dist else None
    if dist and (dist / "index.html").is_file():  # single-container deployment: the API also serves the built SPA
        root = dist.resolve()
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise NotFoundError("Not found.")
            target = (dist / path).resolve()
            if path and target.is_file() and root in target.parents:  # never serve outside the dist folder
                return FileResponse(target)
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
    return app


app = create_app()  # `uvicorn app.main:app` (components are built lazily in lifespan)
