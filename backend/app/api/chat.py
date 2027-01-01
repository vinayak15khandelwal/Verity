import json
from collections.abc import Iterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.container import Container
from app.deps import get_container
from app.errors import LLMError
from app.models import User
from app.rag.pipeline import ChatEvent
from app.schemas import ChatRequest, ChatResponse
from app.ratelimit import limit_chat
from app.security import current_user

router = APIRouter(prefix="/chat", tags=["chat"])


def _sse(events: Iterator[ChatEvent]) -> Iterator[str]:
    for e in events:
        yield f"event: {e.type}\ndata: {json.dumps(e.data, ensure_ascii=False)}\n\n"


@router.post("/stream", dependencies=[Depends(limit_chat)])
def chat_stream(body: ChatRequest, c: Container = Depends(get_container), user: User = Depends(current_user)) -> StreamingResponse:
    turn = c.chat.start_turn(user, body.message, body.conversation_id)  # validation errors -> real HTTP errors
    return StreamingResponse(_sse(c.chat.run_turn(turn)), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("", response_model=ChatResponse, dependencies=[Depends(limit_chat)])
def chat(body: ChatRequest, c: Container = Depends(get_container), user: User = Depends(current_user)) -> ChatResponse:
    """Non-streaming variant: same pipeline, events collected into one JSON body."""
    turn = c.chat.start_turn(user, body.message, body.conversation_id)
    answer, sources, done, escalated = [], [], {}, None
    for e in c.chat.run_turn(turn):
        if e.type == "error":
            raise LLMError(e.data["message"])
        if e.type == "token":
            answer.append(e.data["text"])
        elif e.type == "sources":
            sources = e.data["sources"]
        elif e.type == "escalated":
            escalated = e.data["reason"]
        elif e.type == "done":
            done = e.data
    return ChatResponse(conversation_id=turn.conversation_id, message_id=done["message_id"],
                        answer="".join(answer).strip(), abstained=done["abstained"], sources=sources,
                        cited=done["cited"], latency_ms=done["latency_ms"], cached=done.get("cached", False), unsupported_numbers=done.get("unsupported_numbers", []),
                        escalated=escalated is not None, escalation_reason=escalated)
