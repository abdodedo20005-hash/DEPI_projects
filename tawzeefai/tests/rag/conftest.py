import pytest

import app.llm as llm_module
from app.rag.index import index_all


@pytest.fixture(autouse=True)
def default_llm():
    llm_module.set_llm(None)
    yield
    llm_module.set_llm(None)


@pytest.fixture()
def indexed(db):
    """The database seeded with users/jobs (by the `db` fixture) plus the full RAG index."""
    return index_all(db)
