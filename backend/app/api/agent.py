from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased, selectinload

from app.deps import get_db
from app.errors import ConflictError, NotFoundError
from app.models import Conversation, Message, User
from app.schemas import AgentConversationDetail, AgentConversationRow, AgentReplyIn, MessageOut
from app.security import require_roles

router = APIRouter(prefix="/agent", tags=["agent"], dependencies=[Depends(require_roles("agent", "admin"))])


def _row(db: Session, conv: Conversation) -> dict:
    owner = db.get(User, conv.user_id) if conv.user_id else None
    agent = db.get(User, conv.assigned_agent_id) if conv.assigned_agent_id else None
    count = db.scalar(select(func.count()).select_from(Message).where(Message.conversation_id == conv.id)) or 0
    return dict(id=conv.id, title=conv.title, status=conv.status, escalation_reason=conv.escalation_reason,
                user_email=owner.email if owner else None, assigned_agent_email=agent.email if agent else None,
                escalated_at=conv.escalated_at, updated_at=conv.updated_at, message_count=count)


def _get(db: Session, conversation_id: str) -> Conversation:
    conv = db.scalar(select(Conversation).options(selectinload(Conversation.messages)).where(Conversation.id == conversation_id))
    if conv is None:
        raise NotFoundError("Conversation not found.")
    return conv


@router.get("/conversations", response_model=list[AgentConversationRow])
def queue(status: Literal["escalated", "resolved", "open", "all"] = Query("escalated"), db: Session = Depends(get_db)) -> list[dict]:
    stmt = select(Conversation).order_by(Conversation.escalated_at.asc().nulls_last(), Conversation.updated_at.desc()).limit(200)
    if status == "escalated":  # oldest waiting first
        stmt = stmt.where(Conversation.status == "escalated")
    elif status != "all":
        stmt = select(Conversation).where(Conversation.status == status).order_by(Conversation.updated_at.desc()).limit(200)
    return [_row(db, c) for c in db.scalars(stmt)]


@router.get("/conversations/{conversation_id}", response_model=AgentConversationDetail)
def transcript(conversation_id: str, db: Session = Depends(get_db)) -> dict:
    conv = _get(db, conversation_id)
    return {**_row(db, conv), "messages": [MessageOut.model_validate(m) for m in conv.messages]}


@router.post("/conversations/{conversation_id}/reply", response_model=MessageOut, status_code=201)
def reply(conversation_id: str, body: AgentReplyIn, agent: User = Depends(require_roles("agent", "admin")),
          db: Session = Depends(get_db)) -> Message:
    conv = _get(db, conversation_id)
    if conv.status != "escalated":
        raise ConflictError("Only escalated conversations can receive an agent reply.")
    msg = Message(conversation_id=conv.id, role="agent", content=body.content.strip(), author_id=agent.id, kind="agent")
    db.add(msg)
    if conv.assigned_agent_id is None:
        conv.assigned_agent_id = agent.id
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    return msg


@router.post("/conversations/{conversation_id}/resolve", response_model=AgentConversationRow)
def resolve(conversation_id: str, db: Session = Depends(get_db)) -> dict:
    conv = _get(db, conversation_id)
    if conv.status != "escalated":
        raise ConflictError("This conversation is not escalated.")
    conv.status, conv.resolved_at = "resolved", datetime.now(timezone.utc)
    conv.updated_at = conv.resolved_at
    db.commit()
    return _row(db, conv)
