import json
from pathlib import Path

from sqlalchemy import func, select

from app.models import Chunk
from app.rag.index import chunk_count, ensure_index, index_all

ROOT = Path(__file__).resolve().parents[2]
QA = json.loads((ROOT / "evaluation/data/qa.json").read_text(encoding="utf-8"))


def test_three_collections_are_indexed(db, indexed):
    assert indexed["handbook"] >= 50 and indexed["job_description"] >= 100 and indexed["hire_pattern"] == 12
    assert chunk_count(db) == sum(indexed.values())


def test_handbook_chunks_carry_real_pages_and_sections_and_no_page_furniture(db, indexed):
    chunks = db.scalars(select(Chunk).where(Chunk.doc_type == "handbook")).all()
    assert all(c.page and c.section and c.doc_name == "hr_handbook.pdf" for c in chunks)
    assert {c.page for c in chunks} >= set(range(2, 15))
    assert not [c for c in chunks if c.content.lower().startswith("page ")]


def test_every_gold_fact_is_on_its_gold_page(db, indexed):
    """The page numbers in qa.json come from the PDF: the index must put the same facts on the same pages."""
    by_page: dict[int, str] = {}
    for c in db.scalars(select(Chunk).where(Chunk.doc_type == "handbook")):
        by_page[c.page] = by_page.get(c.page, "") + " " + c.content.lower()
    for q in QA:
        if q["type"] == "policy" and q["answerable"]:
            assert all(f.lower() in by_page[q["source_page"]] for f in q["key_facts"]), q["q_id"]


def test_job_chunks_start_with_the_job_title_so_similar_roles_stay_apart(db, indexed):
    from app.models import Job
    titles = {j.job_id: j.title for j in db.scalars(select(Job))}
    for c in db.scalars(select(Chunk).where(Chunk.doc_type == "job_description")):
        assert c.content.startswith(titles[c.job_id] + ":") and c.page is None


def test_reindexing_is_idempotent_and_ensure_index_does_not_redo_work(db, indexed):
    assert index_all(db) == indexed
    assert db.scalar(select(func.count()).select_from(Chunk)) == sum(indexed.values())
    assert ensure_index(db) is False
