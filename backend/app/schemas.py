from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    filename: str
    size_bytes: int
    status: str
    error: str | None
    page_count: int
    chunk_count: int
    created_at: datetime


class SourceOut(BaseModel):
    n: int
    chunk_id: str
    document_id: str
    filename: str
    page_start: int | None
    page_end: int | None
    score: float
    text: str
    cited: bool


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    role: str
    content: str
    sources: list[SourceOut] | None
    abstained: bool
    latency_ms: int | None
    created_at: datetime
    kind: str | None = None
    cached: bool = False
    my_feedback: str | None = None  # the viewing user's rating, filled in by the router
    grounding_flags: dict | None = None


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    status: str = "open"
    escalation_reason: str | None = None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10_000)  # real limit enforced from settings in the service
    conversation_id: str | None = None


class ChatResponse(BaseModel):
    conversation_id: str
    message_id: str | None  # None when the conversation is with a human agent and the bot stays silent
    answer: str
    abstained: bool
    sources: list[SourceOut]
    cited: list[int]
    latency_ms: int
    cached: bool = False
    escalated: bool = False
    escalation_reason: str | None = None
    unsupported_numbers: list[str] = []


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: str
    role: str
    is_active: bool
    created_at: datetime


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)  # real length rules live in security.validate_password


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class UserPatch(BaseModel):
    role: Literal["user", "agent", "admin"] | None = None
    is_active: bool | None = None


class FeedbackIn(BaseModel):
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=1000)


class AgentReplyIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class AgentConversationRow(BaseModel):
    id: str
    title: str
    status: str
    escalation_reason: str | None
    user_email: str | None
    assigned_agent_email: str | None
    escalated_at: datetime | None
    updated_at: datetime
    message_count: int


class Topic(BaseModel):
    title: str
    summary: str
    prompt: str


class AgentDraft(BaseModel):
    draft: str
    sources: list[SourceOut]


class AgentConversationDetail(AgentConversationRow):
    summary: list[str]
    unanswered: list[str]
    messages: list[MessageOut]


class HealthOut(BaseModel):
    status: str
    embedding_model: str
    vector_count: int
    documents_ready: int
    llm_provider: str
