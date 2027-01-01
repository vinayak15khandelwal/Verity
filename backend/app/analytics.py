"""Dashboard statistics. Everything here is aggregated from real rows; nothing is estimated."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AnswerCache, Conversation, Document, Feedback, Message, User


def _count(db: Session, stmt) -> int:
    return db.scalar(stmt) or 0


def compute_stats(db: Session, days: int = 14) -> dict:
    rag = (Message.role == "assistant") & (Message.kind == "rag")
    rag_total = _count(db, select(func.count()).select_from(Message).where(rag))
    abstained = _count(db, select(func.count()).select_from(Message).where(rag, Message.abstained.is_(True)))
    cached = _count(db, select(func.count()).select_from(Message).where(rag, Message.cached.is_(True)))
    flagged = _count(db, select(func.count()).select_from(Message).where(rag, Message.grounding_flags.is_not(None)))
    avg_latency = db.scalar(select(func.avg(Message.latency_ms)).where(rag, Message.cached.is_(False),
                                                                        Message.latency_ms.is_not(None)))
    feedback = dict(db.execute(select(Feedback.rating, func.count()).group_by(Feedback.rating)).all())

    start = (datetime.now(timezone.utc) - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    per_day = dict(db.execute(
        select(func.date(Message.created_at), func.count()).where(Message.role == "user", Message.created_at >= start)
        .group_by(func.date(Message.created_at))).all())
    series = [{"date": (start + timedelta(days=i)).strftime("%Y-%m-%d"),
               "count": per_day.get((start + timedelta(days=i)).strftime("%Y-%m-%d"), 0)} for i in range(days)]

    unanswered = db.execute(
        select(Message.question, func.count().label("n"), func.max(Message.created_at).label("last"))
        .where(rag, Message.abstained.is_(True), Message.question.is_not(None))
        .group_by(Message.question).order_by(func.count().desc(), func.max(Message.created_at).desc()).limit(10)).all()
    disliked = db.execute(
        select(Message.question, Feedback.comment, Feedback.created_at)
        .join(Message, Message.id == Feedback.message_id).where(Feedback.rating == "down")
        .order_by(Feedback.created_at.desc()).limit(10)).all()

    return {
        "totals": {
            "users": _count(db, select(func.count()).select_from(User)),
            "conversations": _count(db, select(func.count()).select_from(Conversation)),
            "user_messages": _count(db, select(func.count()).select_from(Message).where(Message.role == "user")),
            "documents_ready": _count(db, select(func.count()).select_from(Document).where(Document.status == "ready")),
            "cache_entries": _count(db, select(func.count()).select_from(AnswerCache)),
        },
        "answers": {
            "rag_total": rag_total,
            "abstained": abstained,
            "abstain_rate": round(abstained / rag_total, 3) if rag_total else None,
            "cached": cached,
            "cache_hit_rate": round(cached / rag_total, 3) if rag_total else None,
            "flagged_numbers": flagged,
            "avg_latency_ms": round(avg_latency) if avg_latency is not None else None,
        },
        "conversations_by_status": dict(db.execute(select(Conversation.status, func.count()).group_by(Conversation.status)).all()),
        "escalations_by_reason": dict(db.execute(
            select(Conversation.escalation_reason, func.count()).where(Conversation.escalation_reason.is_not(None))
            .group_by(Conversation.escalation_reason)).all()),
        "intents": dict(db.execute(select(Message.intent, func.count()).where(Message.role == "user", Message.intent.is_not(None))
                                   .group_by(Message.intent)).all()),
        "feedback": {"up": feedback.get("up", 0), "down": feedback.get("down", 0)},
        "messages_per_day": series,
        "top_unanswered": [{"question": q, "count": n, "last_asked": str(last)} for q, n, last in unanswered],
        "recent_negative_feedback": [{"question": q, "comment": c, "created_at": str(t)} for q, c, t in disliked],
    }
