from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.container import Container
from app.deps import get_container, get_db
from app.models import Document
from app.schemas import HealthOut

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut)
def health(c: Container = Depends(get_container), db: Session = Depends(get_db)) -> HealthOut:
    ready = db.scalar(select(func.count()).select_from(Document).where(Document.status == "ready")) or 0
    return HealthOut(status="ok" if c.llm_configured else "degraded", embedding_model=c.embedder.name,
                     vector_count=c.store.count(), documents_ready=ready, llm_provider=c.settings.llm_provider)
