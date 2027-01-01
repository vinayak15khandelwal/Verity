from fastapi import APIRouter, BackgroundTasks, Depends, File, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.container import Container
from app.deps import get_container, get_db
from app.errors import NotFoundError, PayloadTooLarge
from app.models import Document
from app.schemas import DocumentOut
from app.ratelimit import limit_upload
from app.security import require_roles

router = APIRouter(prefix="/documents", tags=["documents"], dependencies=[Depends(require_roles("admin"))])


@router.post("", response_model=DocumentOut, status_code=202, dependencies=[Depends(limit_upload)])
def upload_document(background: BackgroundTasks, file: UploadFile = File(...),
                    c: Container = Depends(get_container), db: Session = Depends(get_db)) -> Document:
    # Read at most limit+1 bytes so an oversized upload can't exhaust memory.
    data = file.file.read(c.settings.max_upload_bytes + 1)
    if len(data) > c.settings.max_upload_bytes:
        raise PayloadTooLarge(f"File exceeds the {c.settings.max_upload_mb} MB limit.")
    doc = c.ingestion.register(db, file.filename or "", file.content_type or "", data)
    background.add_task(c.ingestion.process, doc.id, data)  # 202: processing continues after the response
    return doc


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)) -> list[Document]:
    return list(db.scalars(select(Document).order_by(Document.created_at.desc())))


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, db: Session = Depends(get_db)) -> Document:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("Document not found.")
    return doc


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, c: Container = Depends(get_container), db: Session = Depends(get_db)) -> Response:
    c.ingestion.delete(db, document_id)
    return Response(status_code=204)


@router.post("/reindex", tags=["admin"])
def reindex(c: Container = Depends(get_container)) -> dict:
    return {"chunks_indexed": c.ingestion.reindex()}
