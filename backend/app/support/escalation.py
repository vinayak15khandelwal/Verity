"""Escalation state changes and the fixed (rule-based, not LLM-generated) replies that go with them.

These replies are intentionally static text: they describe a workflow step, they are stored with
kind='canned'/'handoff', and the UI/analytics can tell them apart from model answers.
"""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Conversation, Message

GREETING_REPLY = "Hello! Ask me a question about the documents in the library and I'll answer from them."
THANKS_REPLY = "You're welcome! Ask another question any time."

HANDOFFS = {
    "user_requested": "Of course. I've passed this conversation to a human agent. They'll reply here as soon as they can.",
    "frustration": "I'm sorry this has been frustrating. I've passed this conversation to a human agent who will pick it up here.",
    "repeated_unanswered": "I haven't been able to find this in the documents, so I've passed your conversation to a human agent who can help further.",
}


def handoff_text(reason: str) -> str:
    return HANDOFFS.get(reason, HANDOFFS["user_requested"])


def mark_escalated(conv: Conversation, reason: str) -> None:
    conv.status = "escalated"
    conv.escalation_reason = reason
    conv.escalated_at = datetime.now(timezone.utc)
    conv.resolved_at = None


def escalate_with_message(db: Session, conv: Conversation, reason: str) -> None:
    """Used by the explicit 'Talk to a human' button: mark + leave a transcript entry."""
    mark_escalated(conv, reason)
    db.add(Message(conversation_id=conv.id, role="assistant", content=handoff_text(reason),
                   abstained=False, kind="handoff", sources=[]))
