"""Free-tier behaviour: rate-limit retries, quota fail-over, provider presets, optional-parameter fallback."""
import pytest
from pydantic import BaseModel

import app.llm as llm_module
from app.config import settings
from app.llm import FakeLLM, FallbackLLM, LLMClient, LLMError, OpenAILLM, RateLimitError, extract_json, is_rate_limit


class Out(BaseModel):
    skill: str


class Scripted(LLMClient):
    """Raises the given errors in order, then answers."""
    name, model = "scripted", "scripted"

    def __init__(self, errors, answer='{"skill": "SQL"}'):
        super().__init__()
        self.errors, self.answer, self.attempts = list(errors), answer, 0

    def _complete(self, system, user, max_tokens):
        self.attempts += 1
        if self.errors:
            raise self.errors.pop(0)
        return self.answer


@pytest.fixture()
def sleeps(monkeypatch):
    waited = []
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: waited.append(s))
    return waited


def test_short_rate_limit_is_waited_out_and_retried(sleeps):
    c = Scripted([RateLimitError("429", 2), RateLimitError("429", 3)])
    assert c.complete_json("s", "u", Out).skill == "SQL"
    assert sleeps == [2, 3] and c.attempts == 3


def test_a_long_wait_means_daily_quota_so_fail_immediately(sleeps):
    c = Scripted([RateLimitError("daily quota", 3600)])
    with pytest.raises(RateLimitError):
        c.complete_json("s", "u", Out)
    assert sleeps == [] and c.attempts == 1


def test_gives_up_after_the_retry_budget(sleeps):
    c = Scripted([RateLimitError("429", 1)] * 5)
    with pytest.raises(RateLimitError):
        c.complete_json("s", "u", Out)
    assert c.attempts == settings.llm_max_retries + 1


def test_quota_exhaustion_moves_to_the_next_provider(sleeps):
    first = Scripted([RateLimitError("daily quota", 7200)])
    second = FakeLLM({"Out": {"skill": "Python"}})
    chain = FallbackLLM(first, second)
    assert chain.complete_json("s", "u", Out).skill == "Python" and chain.fallback_used == 1


def test_three_provider_chain():
    a, b = Scripted([LLMError("down")]), Scripted([LLMError("down")])
    c = FakeLLM({"Out": {"skill": "ok"}})
    chain = FallbackLLM(a, b, c)
    assert chain.complete_json("s", "u", Out).skill == "ok" and chain.fallback_used == 2


def test_rate_limit_detection():
    class E(Exception):
        status_code = 429
    assert is_rate_limit(E("x")) and is_rate_limit(Exception("RESOURCE_EXHAUSTED: quota")) and is_rate_limit(Exception("Rate limit reached"))
    assert not is_rate_limit(Exception("invalid api key"))


def test_thinking_blocks_do_not_break_json_extraction():
    assert extract_json('<think>maybe {"a": 0}</think>\n{"skill": "SQL"}') == {"skill": "SQL"}


class Stub(OpenAILLM):
    """OpenAILLM without the openai package: __init__ is replaced; create() is scripted."""

    def __init__(self, model="m", key="k", base_url="", **_):
        LLMClient.__init__(self)
        self.model, self.base_url, self.temperature = model, base_url, 0.0
        self.calls, self.errors = [], []
        outer = self

        class _Completions:
            def create(self, **kw):
                outer.calls.append(kw)
                if outer.errors:
                    raise outer.errors.pop(0)
                msg = type("M", (), {"content": '{"skill": "SQL"}'})()
                return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()

        self._client = type("Cl", (), {"chat": type("Ch", (), {"completions": _Completions()})()})()


def test_unsupported_optional_parameters_are_dropped_automatically():
    c = Stub()
    c.errors = [Exception("Unsupported parameter: reasoning_effort"), Exception("response_format json_object is not supported")]
    assert c.complete_json("s JSON", "u", Out).skill == "SQL"
    assert "reasoning_effort" in c.calls[0] and "reasoning_effort" not in c.calls[-1] and "response_format" not in c.calls[-1]


def test_openai_compatible_429_becomes_rate_limit_error(sleeps):
    c = Stub()
    c.errors = [Exception("Error code: 429 - rate limit"), Exception("429 daily quota")] * 3
    with pytest.raises(RateLimitError):
        c.complete_json("s", "u", Out)


def test_other_provider_errors_are_llm_errors():
    c = Stub()
    c.errors = [Exception("invalid api key")]
    with pytest.raises(LLMError, match="invalid api key"):
        c.complete_json("s", "u", Out)


def test_preset_needs_a_key(monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "")
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        llm_module.build_preset("groq")
    with pytest.raises(LLMError, match="unknown preset"):
        llm_module.build_preset("nonsense")


def test_free_chain_is_built_from_llm_providers(monkeypatch):
    monkeypatch.setattr(llm_module, "OpenAILLM", Stub)
    for k, v in dict(llm_providers="groq, gemini", groq_api_key="g1", gemini_api_key="g2").items():
        monkeypatch.setattr(settings, k, v)
    llm_module.set_llm(None)
    try:
        chain = llm_module.get_llm()
        assert isinstance(chain, FallbackLLM) and chain.name == "groq>gemini"
        assert chain.chain[0].base_url == "https://api.groq.com/openai/v1"
        assert chain.chain[1].base_url.startswith("https://generativelanguage.googleapis.com")
    finally:
        llm_module.set_llm(None)


def test_a_provider_without_a_key_is_skipped(monkeypatch):
    monkeypatch.setattr(llm_module, "OpenAILLM", Stub)
    for k, v in dict(llm_providers="groq,gemini", groq_api_key="g1", gemini_api_key="").items():
        monkeypatch.setattr(settings, k, v)
    llm_module.set_llm(None)
    try:
        assert llm_module.get_llm().name == "groq"
    finally:
        llm_module.set_llm(None)


def test_no_usable_provider_is_an_error(monkeypatch):
    for k, v in dict(llm_providers="groq", groq_api_key="").items():
        monkeypatch.setattr(settings, k, v)
    llm_module.set_llm(None)
    with pytest.raises(LLMError, match="no usable provider"):
        llm_module.get_llm()
