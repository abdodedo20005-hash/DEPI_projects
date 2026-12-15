"""The real-model check command, and the fail-over it relies on.

Groq is the primary and Gemini the fallback, so a bad key, a quota or a timeout must move to the next provider instead
of crashing the request, and the answer cache must never make a dead provider look healthy.
"""
import json

import pytest

import app.llm as llm_module
import scripts.check_llm as check_llm
from app.config import settings
from app.llm import FakeLLM, FallbackLLM, LLMClient, LLMError, build_preset
from tests.test_llm_fallback import Out

PING = {"ok": True, "arabic_hello": "مرحبا", "sum": 42}


class Stub(LLMClient):
    def __init__(self, name: str = "stub", model: str = "stub-1", payload=None, error=None):
        super().__init__()
        self.name, self.model = name, model
        self.payload, self.error = payload or {"skill": "SQL"}, error
        self.cache_when_called: bool | None = None
        self.attempts = 0

    def _complete(self, system: str, user: str, max_tokens: int) -> str:
        self.attempts += 1
        self.cache_when_called = self.cache_enabled
        if self.error:
            raise self.error
        return json.dumps(self.payload)


# ------------------------------------------------------------------ fail-over
def test_a_bad_key_fails_over_to_the_next_provider():
    bad = Stub("groq", "openai/gpt-oss-120b", error=LLMError("Error code: 401 - Invalid API Key"))
    good = Stub("gemini", "models/gemini-2.5-flash")
    chain = FallbackLLM(bad, good)
    assert chain.complete_json("s", "u", Out).skill == "SQL"
    assert chain.fallback_used == 1 and good.attempts == 1


def test_a_timeout_fails_over_to_the_next_provider():
    slow = Stub("groq", "openai/gpt-oss-120b", error=LLMError("Request timed out"))
    good = Stub("gemini", "models/gemini-2.5-flash")
    chain = FallbackLLM(slow, good)
    assert chain.complete_json("s", "u", Out).skill == "SQL"
    assert chain.fallback_used == 1


def test_the_whole_chain_failing_is_a_clear_error():
    chain = FallbackLLM(Stub(error=LLMError("401")), Stub(error=LLMError("quota")))
    with pytest.raises(LLMError, match="every provider in the chain failed"):
        chain.complete_json("s", "u", Out)


# ------------------------------------------------------------------ the cache must not hide a failure
def test_a_cached_answer_would_mask_a_dead_provider():
    client = Stub()
    assert client.complete_json("s", "u", Out).skill == "SQL"
    client.error = LLMError("401 - key revoked")  # the provider is broken now
    assert client.complete_json("s", "u", Out).skill == "SQL"  # ...but the cache answers
    assert client.attempts == 1


def test_with_the_cache_off_a_dead_provider_is_visible_again():
    client = Stub()
    client.cache_enabled = False
    assert client.complete_json("s", "u", Out).skill == "SQL"
    client.error = LLMError("401 - key revoked")
    with pytest.raises(LLMError):
        client.complete_json("s", "u", Out)


# ------------------------------------------------------------------ the command itself
def test_check_llm_switches_the_cache_off_for_its_one_call(monkeypatch, capsys):
    stub = Stub("groq", "openai/gpt-oss-120b", payload=PING)
    monkeypatch.setattr(settings, "llm_providers", "groq")
    monkeypatch.setattr(check_llm, "get_llm", lambda: stub)
    assert check_llm.main() == 0
    assert stub.cache_when_called is False
    output = capsys.readouterr().out
    assert "answered by: groq (openai/gpt-oss-120b)" in output
    assert "fallback fired: no" in output


def test_check_llm_reports_a_fired_fallback(monkeypatch, capsys):
    chain = FallbackLLM(Stub("groq", "openai/gpt-oss-120b", payload=PING, error=LLMError("429 quota")),
                        Stub("gemini", "models/gemini-2.5-flash", payload=PING))
    monkeypatch.setattr(settings, "llm_providers", "groq,gemini")
    monkeypatch.setattr(check_llm, "get_llm", lambda: chain)
    assert check_llm.main() == 0
    output = capsys.readouterr().out
    assert "answered by: gemini (models/gemini-2.5-flash)" in output
    assert "fallback fired: yes" in output


def test_check_llm_exits_two_when_no_real_provider_is_configured(monkeypatch, capsys):
    monkeypatch.setattr(settings, "llm_provider", "fake")
    monkeypatch.setattr(settings, "llm_providers", "")
    assert check_llm.main() == 2
    assert "No real model configured" in capsys.readouterr().out


def test_check_llm_refuses_to_pretend_with_the_fake_provider(monkeypatch, capsys):
    def broken_preset(name):
        raise LLMError("pip install openai")

    monkeypatch.setattr(settings, "llm_providers", "groq,gemini")
    monkeypatch.setattr(check_llm, "get_llm", lambda: FakeLLM({}))
    monkeypatch.setattr(check_llm, "build_preset", broken_preset)
    assert check_llm.main() == 2
    output = capsys.readouterr().out
    assert "fake provider would only hide that" in output and "pip install openai" in output


def test_check_llm_exits_one_when_every_provider_fails(monkeypatch, capsys):
    chain = FallbackLLM(Stub("groq", error=LLMError("401")), Stub("gemini", error=LLMError("400")))
    monkeypatch.setattr(settings, "llm_providers", "groq,gemini")
    monkeypatch.setattr(check_llm, "get_llm", lambda: chain)
    assert check_llm.main() == 1
    output = capsys.readouterr().out
    assert "Tried: groq" in output and "gemini" in output


# ------------------------------------------------------------------ provider presets
def test_the_groq_and_gemini_presets_read_their_own_settings(monkeypatch):
    pytest.importorskip("openai")
    monkeypatch.setattr(settings, "groq_api_key", "g-key")
    monkeypatch.setattr(settings, "groq_model", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "gemini_api_key", "m-key")
    monkeypatch.setattr(settings, "gemini_model", "models/gemini-2.5-flash")
    groq, gemini = build_preset("groq"), build_preset("gemini")
    assert (groq.name, groq.model) == ("groq", "openai/gpt-oss-120b")
    assert (gemini.name, gemini.model) == ("gemini", "models/gemini-2.5-flash")


def test_a_preset_without_a_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "")
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        build_preset("groq")


def test_llm_check_is_wired_into_manage_py():
    import manage

    assert manage.CMDS["llm-check"][-1].endswith("scripts/check_llm.py")
