import json
from pathlib import Path

import pytest

from app.rag.retrieve import MODES, retrieve

ROOT = Path(__file__).resolve().parents[2]
QA = [q for q in json.loads((ROOT / "evaluation/data/qa.json").read_text(encoding="utf-8")) if q["type"] == "policy" and q["answerable"]]


def test_metadata_filter_restricts_the_collection(db, indexed):
    assert {h.chunk.doc_type for h in retrieve(db, "annual leave days", doc_types={"handbook"}, k=10)} == {"handbook"}
    jobs = retrieve(db, "SQL dashboards", doc_types={"job_description"}, job_id="data_analyst", k=10)
    assert jobs and {h.chunk.job_id for h in jobs} == {"data_analyst"}


def test_without_the_filter_other_collections_contaminate_the_results(db, indexed):
    types = {h.chunk.doc_type for h in retrieve(db, "years of experience Python SQL skills", mode="hybrid", k=10)}
    assert types - {"handbook"}


def test_english_and_arabic_questions_reach_the_same_section(db, indexed):
    en = retrieve(db, "How many annual leave days do I get?", doc_types={"handbook"}, k=1)[0].chunk
    ar = retrieve(db, "كام يوم إجازة سنوية بياخدها الموظف؟", doc_types={"handbook"}, k=1)[0].chunk
    assert en.section == ar.section == "4.1 Annual Leave" and en.page == ar.page == 4


def test_unknown_mode_is_an_error(db, indexed):
    with pytest.raises(ValueError, match="unknown retrieval mode"):
        retrieve(db, "x", mode="magic")


def test_an_empty_index_returns_nothing(db):
    assert retrieve(db, "annual leave", doc_types={"handbook"}) == []


def test_hybrid_search_beats_vector_only_search_on_the_gold_pages(db, indexed):
    def hit3(mode):
        ok = [q["source_page"] in [h.chunk.page for h in retrieve(db, q["question"], doc_types={"handbook"}, mode=mode, k=3)
                                   if h.chunk.doc_type == "handbook"] for q in QA]
        return sum(ok) / len(ok)
    assert set(MODES) == {"vector", "hybrid", "hybrid_filter", "hybrid_filter_rerank"}
    assert hit3("hybrid_filter_rerank") >= 0.95 and hit3("hybrid_filter_rerank") > hit3("vector")
