"""Ingestion: upload -> Document row (processing) -> [background] parse, chunk, embed, index."""
import hashlib
import logging
import os
import time

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import session_scope
from app.errors import ConflictError, NotFoundError, ParsingError, PayloadTooLarge, ValidationFailed
from app.models import Chunk, Document
from app.rag.chunking import chunk_pages
from app.rag.embeddings import Embedder
from app.rag.parsing import parse_document
from app.rag.vectorstore import ChromaVectorStore

logger = logging.getLogger(__name__)


class IngestionService:
    def __init__(self, settings: Settings, session_factory: sessionmaker[Session],
                 embedder: Embedder, store: ChromaVectorStore):
        self._s = settings
        self._sf = session_factory
        self._embedder = embedder
        self._store = store

    # -- step 1: synchronous validation + registration (so errors are proper HTTP responses)
    def register(self, db: Session, filename: str, content_type: str, data: bytes) -> Document:
        name = os.path.basename((filename or "").replace("\\", "/")).strip()[:255]
        if not name or not name.lower().endswith(self._s.allowed_extensions):
            raise ValidationFailed(f"Unsupported file type. Allowed: {', '.join(self._s.allowed_extensions)}")
        if not data:
            raise ValidationFailed("The uploaded file is empty.")
        if len(data) > self._s.max_upload_bytes:
            raise PayloadTooLarge(f"File exceeds the {self._s.max_upload_mb} MB limit.")
        digest = hashlib.sha256(data).hexdigest()
        existing = db.scalar(select(Document).where(Document.sha256 == digest))
        if existing:
            raise ConflictError(f"This file was already uploaded as '{existing.filename}'.")
        doc = Document(filename=name, content_type=content_type or "", size_bytes=len(data),
                       sha256=digest, status="processing")
        db.add(doc)
        db.commit()
        return doc

    # -- step 2: heavy work, run in a background task with its own DB session
    def process(self, document_id: str, data: bytes) -> None:
        t0 = time.perf_counter()
        with session_scope(self._sf) as db:
            doc = db.get(Document, document_id)
            if doc is None:  # deleted while queued
                return
            try:
                parsed = parse_document(doc.filename, data, self._s.max_pdf_pages)
                pieces = chunk_pages(parsed.pages, self._s.chunk_size, self._s.chunk_overlap, parsed.is_paged)
                if not pieces:
                    raise ParsingError("No usable text after processing.")
                chunks = [Chunk(document_id=doc.id, ordinal=i, text=p.text,
                                page_start=p.page_start, page_end=p.page_end) for i, p in enumerate(pieces)]
                db.add_all(chunks)
                db.flush()  # assigns chunk ids without committing
                vectors = self._embedder.embed_documents([c.text for c in chunks])
                self._store.add([c.id for c in chunks], doc.id, vectors)  # index before commit
                doc.page_count = len(parsed.pages) if parsed.is_paged else 0
                doc.chunk_count = len(chunks)
                doc.status, doc.error = "ready", None
            except ParsingError as exc:
                self._fail(db, doc, exc.message)
            except Exception:
                logger.exception("Ingestion failed for %s", document_id)
                self._fail(db, doc, "Processing failed unexpectedly. See server logs.")
        logger.info("ingest doc=%s status=%s %.0fms", document_id, self._status(document_id),
                    (time.perf_counter() - t0) * 1000)

    def _status(self, document_id: str) -> str:
        with session_scope(self._sf) as db:
            d = db.get(Document, document_id)
            return d.status if d else "deleted"

    def _fail(self, db: Session, doc: Document, message: str) -> None:
        db.rollback()  # discard half-written chunk rows
        self._store.delete_document(doc.id)  # and any vectors that made it in
        doc = db.get(Document, doc.id)
        if doc:
            doc.status, doc.error, doc.chunk_count = "failed", message, 0

    def delete(self, db: Session, document_id: str) -> None:
        doc = db.get(Document, document_id)
        if doc is None:
            raise NotFoundError("Document not found.")
        self._store.delete_document(document_id)  # vectors first: orphan rows are harmless, orphan vectors aren't
        db.delete(doc)  # chunks removed by ON DELETE CASCADE
        db.commit()

    def reindex(self) -> int:
        """Rebuild the whole vector index from SQLite chunks (e.g. after changing embedding model)."""
        self._store.reset()
        total = 0
        with session_scope(self._sf) as db:
            for doc in db.scalars(select(Document).where(Document.status == "ready")):
                chunks = list(db.scalars(select(Chunk).where(Chunk.document_id == doc.id).order_by(Chunk.ordinal)))
                if chunks:
                    self._store.add([c.id for c in chunks], doc.id,
                                    self._embedder.embed_documents([c.text for c in chunks]))
                    total += len(chunks)
        logger.info("reindexed %d chunks", total)
        return total
