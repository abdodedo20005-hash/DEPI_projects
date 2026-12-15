import pytest

import app.llm as llm_module


@pytest.fixture(autouse=True)
def default_fake_parser():
    """Every test here uses the default dev parser (LLM_PROVIDER=fake), never a leftover FakeLLM from another test."""
    llm_module.set_llm(None)
    yield
    llm_module.set_llm(None)
