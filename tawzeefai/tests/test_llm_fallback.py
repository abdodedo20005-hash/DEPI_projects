import pytest
from pydantic import BaseModel

import app.llm as llm_module
from app.config import settings
from app.llm import FakeLLM, FallbackLLM, LLMClient, LLMError, build_client


class Out(BaseModel):
    skill: str


class Broken(LLMClient):
    name, model = "broken", "broken"

    def _complete(self, system, user, max_tokens):
        raise LLMError("rate limit")


def test_fallback_answers_when_the_primary_fails():
    fb = FakeLLM({"Out": {"skill": "SQL"}})
    llm = FallbackLLM(Broken(), fb)
    assert llm.complete_json("sys", "user", Out).skill == "SQL"
    assert llm.fallback_used == 1 and len(fb.calls) == 1


def test_fallback_is_not_touched_when_the_primary_works():
    primary, secondary = FakeLLM({"Out": {"skill": "A"}}), FakeLLM({"Out": {"skill": "B"}})
    assert FallbackLLM(primary, secondary).complete_json("sys", "user", Out).skill == "A"
    assert secondary.calls == []


def test_both_failing_raises():
    with pytest.raises(LLMError):
        FallbackLLM(Broken(), Broken()).complete_json("sys", "user", Out)


def test_call_cap_protects_the_budget(monkeypatch):
    monkeypatch.setattr(settings, "llm_max_calls", 1)
    llm = FakeLLM({"__text__": "hello"})
    llm.complete_text("s", "one")
    with pytest.raises(LLMError, match="LLM_MAX_CALLS"):
        llm.complete_text("s", "two")


@pytest.mark.parametrize("raw,expected", [("0", 0.0), ("0.7", 0.7), ("", None), ("default", None)])
def test_temperature_setting(monkeypatch, raw, expected):
    monkeypatch.setattr(settings, "llm_temperature", raw)
    assert settings.temperature == expected


def test_unknown_provider_is_a_clear_error():
    with pytest.raises(LLMError, match="unknown LLM provider"):
        build_client("nonsense")


def test_get_llm_builds_a_fallback_chain_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "fake")
    monkeypatch.setattr(settings, "llm_fallback_provider", "fake")
    llm_module.set_llm(None)
    try:
        assert isinstance(llm_module.get_llm(), FallbackLLM)
    finally:
        llm_module.set_llm(None)


def test_missing_key_is_reported(monkeypatch):
    # no importorskip: build_client validates the key before it imports the optional SDK, so this runs everywhere
    with pytest.raises(LLMError, match="API key"):
        build_client("anthropic", model="claude-haiku-5-5", api_key="")
