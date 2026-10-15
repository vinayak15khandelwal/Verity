from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.deps import get_db
from app.errors import NotFoundError
from app.models import Conversation, Feedback, User
from app.schemas import ConversationDetail, ConversationOut, MessageOut
from app.security import current_user
from app.support.escalation import escalate_with_message

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _own(db: Session, user: User, conversation_id: str, *, load_messages: bool = False) -> Conversation:
    stmt = select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user.id)
    if load_messages:
        stmt = stmt.options(selectinload(Conversation.messages))
    conv = db.scalar(stmt)
    if conv is None:  # same 404 for "missing" and "someone else's"
        raise NotFoundError("Conversation not found.")
    return conv


@router.get("", response_model=list[ConversationOut])
def list_conversations(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[Conversation]:
    return list(db.scalars(select(Conversation).where(Conversation.user_id == user.id)
                           .order_by(Conversation.updated_at.desc()).limit(100)))


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> ConversationDetail:
    conv = _own(db, user, conversation_id, load_messages=True)
    ratings = dict(db.execute(select(Feedback.message_id, Feedback.rating)
                              .where(Feedback.user_id == user.id, Feedback.message_id.in_([m.id for m in conv.messages]))).all())
    detail = ConversationDetail.model_validate(conv)
    for m in detail.messages:
        m.my_feedback = ratings.get(m.id)
    return detail


@router.post("/{conversation_id}/escalate", response_model=ConversationOut)
def escalate(conversation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Conversation:
    """The 'Talk to a human' button."""
    conv = _own(db, user, conversation_id)
    if conv.status != "escalated":
        escalate_with_message(db, conv, "user_requested")
        db.commit()
    return conv


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    db.delete(_own(db, user, conversation_id))
    db.commit()
    return Response(status_code=204)
