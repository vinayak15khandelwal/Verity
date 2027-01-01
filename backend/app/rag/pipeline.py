"""The chat pipeline: the heart of the product.

    question -> intent + frustration (rules / embedding)
       |-- conversation already escalated  -> store message, a human will reply
       |-- wants a human / very frustrated -> escalate, fixed handoff reply
       |-- greeting / thanks               -> fixed friendly reply (no retrieval, no LLM)
       '-- question -> [answer cache] -> (rewrite using history) -> retrieve top-k -> relevance gate
                    -> prompt (system + history + numbered docs + question) -> LLM stream
                    -> parse citations -> persist -> (escalate after repeated unanswered questions)
"""
import logging
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import session_scope
from app.errors import LLMError, NotFoundError, ValidationFailed
from app.models import Conversation, Message, User
from app.rag import prompts
from app.rag.cache import AnswerCache
from app.rag.grounding import unsupported_numbers
from app.rag.llm import ChatMessage, LLMClient
from app.rag.retrieval import RetrievedChunk, Retriever
from app.support import catalog, escalation
from app.support.frustration import frustration_score
from app.support.intents import IntentClassifier

logger = logging.getLogger(__name__)
_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


@dataclass
class ChatEvent:
    type: str  # meta | token | sources | escalated | done | error
    data: dict = field(default_factory=dict)


@dataclass
class Turn:
    conversation_id: str
    question: str
    history: list[ChatMessage]
    started: float
    intent: str
    mode: str                    # "bot" | "human" (conversation already escalated, an agent replies)
    escalate_reason: str | None  # decided up-front (user_requested | frustration), or the existing reason in human mode
    unanswered_streak: int       # consecutive abstained RAG answers immediately before this turn


def extract_citations(answer: str, n_sources: int) -> list[int]:
    found: set[int] = set()
    for group in _CITATION.findall(answer):
        for num in re.split(r"\s*,\s*", group):
            if 1 <= int(num) <= n_sources:
                found.add(int(num))
    return sorted(found)


def _source_payload(i: int, c: RetrievedChunk, cited: bool) -> dict:
    return {"n": i, "chunk_id": c.chunk_id, "document_id": c.document_id, "filename": c.filename,
            "page_start": c.page_start, "page_end": c.page_end, "score": c.score, "text": c.text, "cited": cited}


class ChatService:
    def __init__(self, settings: Settings, session_factory: sessionmaker[Session], retriever: Retriever,
                 llm: LLMClient, classifier: IntentClassifier, cache: AnswerCache):
        self._s, self._sf, self._retriever, self._llm = settings, session_factory, retriever, llm
        self._classifier, self._cache = classifier, cache

    # ---- phase 1: validate, authorize, classify, persist the user message
    def start_turn(self, user: User, question: str, conversation_id: str | None) -> Turn:
        question = question.strip()
        if not question:
            raise ValidationFailed("Message cannot be empty.")
        if len(question) > self._s.max_question_chars:
            raise ValidationFailed(f"Message is too long (max {self._s.max_question_chars} characters).")
        if prompts.looks_like_injection(question):
            logger.warning("possible prompt-injection attempt flagged: %r", question[:120])
        intent = self._classifier.classify(question)
        frustration = frustration_score(question)

        with session_scope(self._sf) as db:
            if conversation_id:
                conv = db.get(Conversation, conversation_id)
                if conv is None or conv.user_id != user.id:  # 404, not 403: don't reveal other users' ids
                    raise NotFoundError("Conversation not found.")
            else:
                conv = Conversation(title=question[:60], user_id=user.id)
                db.add(conv)
                db.flush()
            history = self._load_history(db, conv.id)
            streak = self._unanswered_streak(db, conv.id)
            if conv.status == "resolved":  # the customer wrote again: back to the bot
                conv.status, conv.resolved_at, conv.escalation_reason = "open", None, None

            reason: str | None = None
            mode = "bot"
            if conv.status == "escalated":
                mode, reason = "human", conv.escalation_reason
            elif intent.intent == "human_request":
                reason = "user_requested"
            elif intent.intent != "catalog" and frustration >= self._s.frustration_threshold:
                reason = "frustration"
            if reason and mode == "bot":
                escalation.mark_escalated(conv, reason)

            db.add(Message(conversation_id=conv.id, role="user", content=question,
                           intent=intent.intent, frustration=frustration))
            conv.updated_at = datetime.now(timezone.utc)
            logger.info("turn conv=%s intent=%s(%s) frustration=%.2f mode=%s escalate=%s",
                        conv.id, intent.intent, intent.method, frustration, mode, reason)
            return Turn(conv.id, question, history, time.perf_counter(), intent.intent, mode, reason, streak)

    def _load_history(self, db: Session, conversation_id: str) -> list[ChatMessage]:
        if self._s.history_messages == 0:
            return []
        rows = db.scalars(select(Message).where(Message.conversation_id == conversation_id,
                                                Message.role.in_(("user", "assistant")),
                                                Message.intent.is_distinct_from("catalog"),
                                                Message.kind.is_distinct_from("catalog"))
                          .order_by(Message.created_at.desc(), Message.id.desc())
                          .limit(self._s.history_messages)).all()
        return [ChatMessage(m.role, m.content) for m in reversed(rows)]  # type: ignore[arg-type]

    @staticmethod
    def _unanswered_streak(db: Session, conversation_id: str) -> int:
        rows = db.scalars(select(Message).where(Message.conversation_id == conversation_id,
                                                Message.role == "assistant", Message.kind == "rag")
                          .order_by(Message.created_at.desc(), Message.id.desc()).limit(5)).all()
        streak = 0
        for m in rows:
            if not m.abstained:
                break
            streak += 1
        return streak

    # ---- phase 2: generate (this is the generator handed to StreamingResponse)
    def run_turn(self, turn: Turn) -> Iterator[ChatEvent]:
        yield ChatEvent("meta", {"conversation_id": turn.conversation_id, "intent": turn.intent})
        try:
            if turn.mode == "human":  # an agent owns this conversation; the bot stays silent
                yield ChatEvent("escalated", {"reason": turn.escalate_reason, "waiting": True})
                yield ChatEvent("done", {"message_id": None, "abstained": False, "cited": [], "cached": False,
                                         "latency_ms": self._ms(turn), "rewritten_query": None})
                return
            if turn.escalate_reason:
                yield from self._finish(turn, turn.question, escalation.handoff_text(turn.escalate_reason), [], [],
                                        abstained=False, kind="handoff", emit_answer=True,
                                        announce_escalation=turn.escalate_reason)
                return
            if turn.intent == "catalog":
                with session_scope(self._sf) as db:
                    text = catalog.overview(db, turn.question)
                yield from self._finish(turn, turn.question, text, [], [], abstained=False,
                                        kind="catalog", emit_answer=True)
                return
            if turn.intent in ("greeting", "thanks"):
                text = escalation.GREETING_REPLY if turn.intent == "greeting" else escalation.THANKS_REPLY
                yield from self._finish(turn, turn.question, text, [], [], abstained=False, kind="canned", emit_answer=True)
                return
            yield from self._answer_question(turn)
        except LLMError as exc:
            logger.warning("turn failed: %s", exc.message)
            yield ChatEvent("error", {"message": exc.message})
        except Exception:
            logger.exception("unexpected pipeline failure")
            yield ChatEvent("error", {"message": "Something went wrong while answering. Please try again."})

    def _answer_question(self, turn: Turn) -> Iterator[ChatEvent]:
        cache_key = None
        if self._cache.enabled and not turn.history:
            with session_scope(self._sf) as db:
                cache_key = self._cache.key(db, turn.question)
                hit = self._cache.get(db, cache_key)
            if hit:
                logger.info("cache hit conv=%s", turn.conversation_id)
                yield from self._finish(turn, turn.question, hit.answer, hit.sources, hit.cited, abstained=False,
                                        kind="rag", emit_answer=True, cached=True)
                return

        t0 = time.perf_counter()
        query = self._rewrite(turn)
        t_rewrite = time.perf_counter()
        chunks = self._retrieve(query)
        t_retrieve = time.perf_counter()
        timings = {"rewrite_ms": round((t_rewrite - t0) * 1000), "retrieval_ms": round((t_retrieve - t_rewrite) * 1000)}

        if not chunks:  # relevance gate: don't even call the LLM
            yield from self._finish(turn, query, prompts.NOT_FOUND, [], [], abstained=True, kind="rag", emit_answer=True,
                                    timings=timings)
            return

        parts: list[str] = []
        t_gen = time.perf_counter()
        for token in self._generate(turn.question, turn.history, chunks):
            if not parts:
                timings["first_token_ms"] = round((time.perf_counter() - t_gen) * 1000)
            parts.append(token)
            yield ChatEvent("token", {"text": token})
        timings["generation_ms"] = round((time.perf_counter() - t_gen) * 1000)
        answer = "".join(parts).strip()
        abstained = answer.startswith(prompts.NOT_FOUND)
        cited = [] if abstained else extract_citations(answer, len(chunks))
        if not abstained and not cited:
            logger.warning("answer produced without citations")
        shown = [] if abstained else [_source_payload(i, c, i in cited) for i, c in enumerate(chunks, 1)]
        yield from self._finish(turn, query, answer, shown, cited, abstained=abstained, kind="rag",
                                emit_answer=False, cache_key=cache_key, timings=timings)

    def _retrieve(self, query: str) -> list[RetrievedChunk]:
        with session_scope(self._sf) as db:
            return self._retriever.retrieve(db, query, self._s.top_k, self._s.min_score)

    def _generate(self, question: str, history: list[ChatMessage], chunks: list[RetrievedChunk]) -> Iterator[str]:
        context = prompts.build_context([
            (c.filename + (f", p.{c.page_start}" if c.page_start else ""), c.text) for c in chunks
        ])
        messages = prompts.build_answer_messages(history, question, context)
        yield from self._llm.stream(prompts.SYSTEM_PROMPT, messages)

    def draft(self, question: str) -> dict:
        """Read-only RAG. Never start a turn, update cache or persist a message."""
        chunks = self._retrieve(question)
        if not chunks:
            raise ValidationFailed("No relevant document found. Write a manual reply.")
        answer = "".join(self._generate(question, [], chunks)).strip()
        cited = extract_citations(answer, len(chunks))
        if (not cited or answer.startswith(prompts.NOT_FOUND)
                or any(int(n) not in cited for group in _CITATION.findall(answer) for n in re.findall(r"\d+", group))
                or unsupported_numbers(answer, [chunks[i - 1].text for i in cited])):
            raise ValidationFailed("No supported, cited draft available. Review the documents and reply manually.")
        sources = [_source_payload(i, chunks[i - 1], True) for i in cited]
        # Agent replies are plain text. Preserve references when the customer receives the edited reply.
        references = [f"[{s['n']}] {s['filename']}" + (f", p. {s['page_start']}" if s["page_start"] else "")
                      for s in sources]
        draft = answer + "\n\n" + "\n".join(references)
        if len(draft) > 4000:
            raise ValidationFailed("Draft exceeds the reply limit. Write a shorter reply manually.")
        return {"draft": draft, "sources": sources}

    def _rewrite(self, turn: Turn) -> str:
        if not turn.history:
            return turn.question
        try:
            out = self._llm.generate(prompts.REWRITE_SYSTEM, prompts.build_rewrite_messages(turn.history, turn.question))
            out = out.strip().strip('"').splitlines()[0][:500] if out.strip() else ""
            return out or turn.question
        except LLMError as exc:  # degrade gracefully: retrieve with the raw question
            logger.warning("query rewrite failed (%s); using raw question", exc.message)
            return turn.question

    @staticmethod
    def _ms(turn: Turn) -> int:
        return int((time.perf_counter() - turn.started) * 1000)

    def _finish(self, turn: Turn, query: str, answer: str, shown: list, cited: list, *, abstained: bool,
                kind: str, emit_answer: bool, cached: bool = False, cache_key: str | None = None,
                announce_escalation: str | None = None, timings: dict | None = None) -> Iterator[ChatEvent]:
        if emit_answer:
            yield ChatEvent("token", {"text": answer})
        # Repeated unanswered questions: offer a human instead of failing a third time.
        escalate = announce_escalation
        if kind == "rag" and abstained and turn.unanswered_streak + 1 >= self._s.unanswered_escalation_after:
            escalate = "repeated_unanswered"
            extra = "\n\n" + escalation.handoff_text(escalate)
            answer += extra
            yield ChatEvent("token", {"text": extra})

        # Deterministic check for invented figures: numbers in the answer that appear in neither the sources nor the question.
        flagged: list[str] = []
        if kind == "rag" and not abstained and shown:
            flagged = unsupported_numbers(answer, [src["text"] for src in shown] + [turn.question])
            if flagged:
                logger.warning("answer states figures absent from its sources: %s", flagged)
        latency = self._ms(turn)
        rewritten = query if query != turn.question else None
        with session_scope(self._sf) as db:
            msg = Message(conversation_id=turn.conversation_id, role="assistant", content=answer, sources=shown,
                          abstained=abstained, rewritten_query=rewritten, latency_ms=latency, kind=kind,
                          cached=cached, question=turn.question if kind == "rag" else None,
                          grounding_flags={"unsupported_numbers": flagged} if flagged else None)
            db.add(msg)
            db.flush()
            conv = db.get(Conversation, turn.conversation_id)
            if conv:
                conv.updated_at = datetime.now(timezone.utc)
                if escalate and conv.status != "escalated":
                    escalation.mark_escalated(conv, escalate)
            if cache_key and not abstained and cited:
                self._cache.put(db, cache_key, turn.question, answer, shown, cited)
            message_id = msg.id
        if kind == "rag":
            yield ChatEvent("sources", {"sources": shown})
        if escalate:
            yield ChatEvent("escalated", {"reason": escalate, "waiting": True})
        if timings:
            logger.info("timings conv=%s %s total_ms=%d", turn.conversation_id, timings, latency)
        yield ChatEvent("done", {"message_id": message_id, "abstained": abstained, "cited": cited, "cached": cached,
                                 "latency_ms": latency, "rewritten_query": rewritten,
                                 "unsupported_numbers": flagged, "timings": timings or {}})
