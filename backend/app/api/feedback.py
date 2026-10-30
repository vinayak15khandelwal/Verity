from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db
from app.errors import NotFoundError
from app.models import Conversation, Feedback, Message, User
from app.schemas import FeedbackIn
from app.security import current_user

router = APIRouter(tags=["feedback"])


@router.post("/messages/{message_id}/feedback")
def rate_message(message_id: str, body: FeedbackIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Thumbs up/down on an assistant answer in one of the caller's own conversations. Re-posting changes the rating."""
    msg = db.scalar(select(Message).join(Conversation, Conversation.id == Message.conversation_id)
                    .where(Message.id == message_id, Message.role == "assistant", Conversation.user_id == user.id))
    if msg is None:
        raise NotFoundError("Message not found.")
    fb = db.scalar(select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == user.id))
    if fb is None:
        fb = Feedback(message_id=message_id, user_id=user.id, rating=body.rating, comment=body.comment)
        db.add(fb)
    else:
        fb.rating, fb.comment = body.rating, body.comment
    db.commit()
    return {"message_id": message_id, "rating": fb.rating}
