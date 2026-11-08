import pytest

from app.config import Settings
from app.errors import LLMError
from app.rag.llm import GeminiClient, OpenAICompatClient, UnconfiguredLLM, _friendly, build_llm


class Boom(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


@pytest.mark.parametrize("exc,expected", [
    (Boom("429 RESOURCE_EXHAUSTED quota", 429), "rate-limited"),
    (Boom("API key not valid", 400), "credentials"),
    (Boom("forbidden", 403), "credentials"),
    (Boom("request timed out"), "timed out"),
    (Boom("something odd with secret sk-123"), "request failed"),
])
def test_provider_errors_are_mapped_and_never_leak_details(exc, expected):
    err = _friendly(exc)
    assert isinstance(err, LLMError) and expected in err.message
    assert "sk-123" not in err.message


def test_missing_keys_raise_clear_configuration_errors():
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        GeminiClient(Settings(_env_file=None, gemini_api_key=""))
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        OpenAICompatClient(Settings(_env_file=None, openai_api_key=""))


def test_provider_selection():
    assert isinstance(build_llm(Settings(_env_file=None, llm_provider="gemini", gemini_api_key="k")), GeminiClient)
    assert isinstance(build_llm(Settings(_env_file=None, llm_provider="openai", openai_api_key="k")), OpenAICompatClient)


def test_unconfigured_llm_raises_on_both_paths():
    llm = UnconfiguredLLM("not set")
    with pytest.raises(LLMError):
        llm.generate("s", [])
    with pytest.raises(LLMError):
        list(llm.stream("s", []))
