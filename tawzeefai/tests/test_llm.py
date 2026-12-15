import pytest
from pydantic import BaseModel

from app.embeddings import cosine, embed
from app.llm import FakeLLM, LLMError, extract_json


class Out(BaseModel):
    skill: str
    years: int


def test_extract_json_variants():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! Here you go: {"a": {"b": 2}} Hope it helps') == {"a": {"b": 2}}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_fake_llm_structured_output():
    llm = FakeLLM({"Out": {"skill": "SQL", "years": 3}})
    assert llm.complete_json("sys", "user", Out) == Out(skill="SQL", years=3)


def test_retry_once_then_success():
    answers = iter(["not json", '{"skill": "SQL", "years": 2}'])
    llm = FakeLLM({"Out": lambda s, u: next(answers)})
    assert llm.complete_json("sys", "user", Out).years == 2
    assert "previous answer was invalid" in llm.calls[1][1]


def test_fails_after_retry():
    llm = FakeLLM({"Out": '{"skill": "SQL"}'})  # missing field, every time
    with pytest.raises(LLMError):
        llm.complete_json("sys", "user", Out)
    assert len(llm.calls) == 2


def test_cache_avoids_second_call():
    llm = FakeLLM({"Out": {"skill": "SQL", "years": 1}})
    llm.complete_json("sys", "same prompt", Out)
    llm.complete_json("sys", "same prompt", Out)
    assert len(llm.calls) == 1


def test_unregistered_schema_is_an_error():
    with pytest.raises(LLMError):
        FakeLLM().complete_json("sys", "user", Out)


def test_fake_embeddings_are_deterministic_and_meaningful():
    a, b, c = embed(["python pandas dashboards", "python pandas reports", "marketing campaigns budget"])
    assert embed(["python pandas dashboards"])[0] == a
    assert cosine(a, b) > cosine(a, c)
