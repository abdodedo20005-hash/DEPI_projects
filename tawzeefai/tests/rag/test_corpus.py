"""The policy corpus is real documentation: every document parses into citable, structure-aware chunks.

These tests fail if a document stops parsing, a chunk loses its heading path, a table is torn away from its header, or the
question bank points at a document or section that no longer exists.
"""
import json
from pathlib import Path

from app.rag.corpus import MAX_CHARS, corpus_documents, load_corpus

ROOT = Path(__file__).resolve().parents[2]
BANK = json.loads((ROOT / "evaluation/data/policy_questions.json").read_text(encoding="utf-8"))
CHUNKS = load_corpus()


def test_the_demo_company_corpus_is_loaded():
    assert len(corpus_documents()) >= 12
    assert len(CHUNKS) >= 120


def test_every_chunk_is_citable_and_bounded():
    for chunk in CHUNKS:
        assert chunk.doc_type == "policy"
        assert chunk.doc_name.endswith(".md")
        # "document > section" at minimum: an answer must be able to say where it came from
        assert chunk.section and " > " in chunk.section
        assert 0 < len(chunk.content) <= MAX_CHARS


def test_heading_path_keeps_the_subsection():
    sections = [c.section for c in CHUNKS if "Carry-over" in c.section]
    assert sections and all("Annual leave" in s for s in sections)


def test_tables_are_kept_with_their_header_row():
    tables = [c for c in CHUNKS if "|" in c.content]
    assert tables
    for chunk in tables:
        rows = [line for line in chunk.content.splitlines() if line.strip().startswith("|")]
        assert len(rows) >= 2, chunk.section  # header + at least one data row


def test_the_fictional_company_note_is_not_retrievable():
    assert not any("fictional" in c.content.lower() for c in CHUNKS)


def test_every_banked_question_points_at_a_real_document_and_section():
    for item in BANK:
        if not item["answerable"]:
            continue
        hits = [c for c in CHUNKS if c.doc_name == item["expected_doc"]
                and item["expected_section"].lower() in (c.section or "").lower()]
        assert hits, f"{item['id']}: no chunk in {item['expected_doc']} under {item['expected_section']}"


def test_the_bank_covers_every_area_and_keeps_unanswerable_controls():
    assert len(BANK) >= 80
    assert len({item["area"] for item in BANK if item["answerable"]}) >= 12
    assert sum(1 for item in BANK if not item["answerable"]) >= 10
    for item in BANK:
        if item["answerable"]:
            assert item["key_facts"], item["id"]
