"""A fingerprint of the indexed knowledge base: changes whenever a document becomes ready, is deleted or replaced.
Used to invalidate the answer cache and to rebuild the in-memory BM25 index."""
import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document


def knowledge_base_version(db: Session) -> str:
    shas = sorted(db.scalars(select(Document.sha256).where(Document.status == "ready")))
    return hashlib.sha256("\n".join(shas).encode()).hexdigest()
