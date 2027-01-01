"""Customer-facing projections of the same ready documents used for retrieval."""
import re
from pathlib import PurePosixPath

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Chunk, Document
from app.schemas import Topic


def topics(db: Session) -> list[Topic]:
    rows = db.execute(
        select(Document.filename, func.substr(Chunk.text, 1, 240))
        .join(Chunk, Chunk.document_id == Document.id)
        .where(Document.status == "ready", Chunk.ordinal == 0)
        .order_by(Document.filename, Document.id)
    )
    result = []
    for filename, excerpt in rows:
        stem = PurePosixPath(filename.replace("\\", "/")).stem
        title = re.sub(r"[-_\s]+", " ", stem).strip() or "Document"
        summary = " ".join(excerpt.replace("#", "").split())
        if len(summary) > 150:
            summary = summary[:149].rsplit(" ", 1)[0] + "…"
        result.append(Topic(title=title, summary=summary, prompt=f"Show me the topic “{title}”"))
    return result


def overview(db: Session, question: str) -> str:
    items = topics(db)
    if question.casefold().startswith("show me the topic “"):
        matches = [t for t in items if t.prompt.casefold() == question.casefold()]
        if not matches:
            return "That topic is no longer available. Ask what topics are available to refresh the list."
        items = matches
    if not items:
        return "There are no indexed documents yet. An administrator can add documents to the library."
    lines = [f"- {t.title} — {t.summary}" for t in items[:12]]
    if len(items) > 12:
        lines.append(f"Plus {len(items) - 12} more. Open a new chat to browse all topics.")
    if len(items) == 1:
        return f"{items[0].title}\n\n{items[0].summary}"
    return "You can ask about these documents.\n\n" + "\n".join(lines)
