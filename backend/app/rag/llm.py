"""LLM provider adapters behind one small interface.

The rest of the app only knows `LLMClient.generate` / `.stream`. Every provider error is
converted to LLMError so routes never leak SDK exception types or API keys.
"""
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal, Protocol

from app.config import Settings
from app.errors import LLMError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["user", "assistant"]
    content: str


class LLMClient(Protocol):
    def generate(self, system: str, messages: list[ChatMessage]) -> str: ...
    def stream(self, system: str, messages: list[ChatMessage]) -> Iterator[str]: ...


def _friendly(exc: Exception) -> LLMError:
    text = str(exc)
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code == 429 or "RESOURCE_EXHAUSTED" in text or "rate limit" in text.lower():
        return LLMError("The language model is rate-limited right now. Please retry in a moment.")
    if code in (401, 403) or "API key" in text:
        return LLMError("The language model rejected the API credentials. Check the server configuration.")
    if "timed out" in text.lower() or "timeout" in text.lower():
        return LLMError("The language model timed out. Please try again.")
    return LLMError("The language model request failed.")


class GeminiClient:
    def __init__(self, s: Settings):
        if not s.gemini_api_key:
            raise LLMError("GEMINI_API_KEY is not configured.")
        from google import genai
        from google.genai import types

        self._types = types
        self._client = genai.Client(
            api_key=s.gemini_api_key,
            http_options=types.HttpOptions(timeout=int(s.llm_timeout_s * 1000)),
        )
        self._model = s.gemini_model
        self._s = s

    def _request(self, system: str, messages: list[ChatMessage]) -> dict:
        t = self._types
        contents = [
            t.Content(role="user" if m.role == "user" else "model", parts=[t.Part.from_text(text=m.content)])
            for m in messages
        ]
        cfg = dict(system_instruction=system, temperature=self._s.llm_temperature,
                   max_output_tokens=self._s.llm_max_output_tokens)
        if self._s.gemini_thinking_budget is not None:
            cfg["thinking_config"] = t.ThinkingConfig(thinking_budget=self._s.gemini_thinking_budget)
        return {"model": self._model, "contents": contents, "config": t.GenerateContentConfig(**cfg)}

    def generate(self, system: str, messages: list[ChatMessage]) -> str:
        try:
            text = self._client.models.generate_content(**self._request(system, messages)).text
        except Exception as exc:
            logger.exception("Gemini generate failed")
            raise _friendly(exc) from exc
        if not text:
            raise LLMError("The language model returned an empty response (it may have been blocked).")
        return text

    def stream(self, system: str, messages: list[ChatMessage]) -> Iterator[str]:
        produced = False
        try:
            for chunk in self._client.models.generate_content_stream(**self._request(system, messages)):
                if chunk.text:
                    produced = True
                    yield chunk.text
        except Exception as exc:
            logger.exception("Gemini stream failed")
            raise _friendly(exc) from exc
        if not produced:
            raise LLMError("The language model returned an empty response (it may have been blocked).")


class OpenAICompatClient:
    """Works with OpenAI and any OpenAI-compatible server (Groq, Ollama, vLLM...)."""

    def __init__(self, s: Settings):
        if not s.openai_api_key:
            raise LLMError("OPENAI_API_KEY is not configured.")
        from openai import OpenAI

        self._client = OpenAI(api_key=s.openai_api_key, base_url=s.openai_base_url, timeout=s.llm_timeout_s)
        self._model = s.openai_model
        self._s = s

    def _payload(self, system: str, messages: list[ChatMessage]) -> dict:
        msgs = [{"role": "system", "content": system}] + [{"role": m.role, "content": m.content} for m in messages]
        return {"model": self._model, "messages": msgs, "temperature": self._s.llm_temperature,
                "max_tokens": self._s.llm_max_output_tokens}

    def generate(self, system: str, messages: list[ChatMessage]) -> str:
        try:
            resp = self._client.chat.completions.create(**self._payload(system, messages))
        except Exception as exc:
            logger.exception("OpenAI generate failed")
            raise _friendly(exc) from exc
        text = resp.choices[0].message.content if resp.choices else None
        if not text:
            raise LLMError("The language model returned an empty response.")
        return text

    def stream(self, system: str, messages: list[ChatMessage]) -> Iterator[str]:
        produced = False
        try:
            for chunk in self._client.chat.completions.create(**self._payload(system, messages), stream=True):
                if chunk.choices and chunk.choices[0].delta.content:
                    produced = True
                    yield chunk.choices[0].delta.content
        except Exception as exc:
            logger.exception("OpenAI stream failed")
            raise _friendly(exc) from exc
        if not produced:
            raise LLMError("The language model returned an empty response.")


def build_llm(s: Settings) -> LLMClient:
    return GeminiClient(s) if s.llm_provider == "gemini" else OpenAICompatClient(s)


class UnconfiguredLLM:
    """Placeholder used when no API key is set. It never fabricates an answer: every call
    fails with a clear configuration error, while uploads/retrieval keep working."""

    def __init__(self, reason: str):
        self._reason = reason

    def generate(self, system: str, messages: list[ChatMessage]) -> str:
        raise LLMError(self._reason)

    def stream(self, system: str, messages: list[ChatMessage]) -> Iterator[str]:
        raise LLMError(self._reason)
        yield  # pragma: no cover  (makes this a generator)
