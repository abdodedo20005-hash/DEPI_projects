"""Regression floors for the RAG answers (set a little below the measured numbers; the real report is evaluation/run_rag.py)."""
import json
from pathlib import Path

import pytest

import app.rag.answer as answer_module
from app.contracts import answer_policy
from app.db import SessionLocal
from app.llm import FakeLLM, set_llm
from app.rag.answer import (answer_from_hits, answer_handbook, answer_job_question, collection_df, collection_stems,
                            fully_covered, rank_jobs)
from app.rag.retrieve import retrieve

ROOT = Path(__file__).resolve().parents[2]
QA = json.loads((ROOT / "evaluation/data/qa.json").read_text(encoding="utf-8"))


def _rate(flags):
    return sum(flags) / len(flags)


def test_answers_cite_the_right_page_and_contain_the_gold_facts(indexed):
    items = [q for q in QA if q["type"] == "policy" and q["answerable"]]
    answers = [(q, answer_handbook(q["question"])) for q in items]
    assert _rate([a.found for _, a in answers]) >= 0.9
    assert _rate([a.found and a.sources[0].page == q["source_page"] for q, a in answers]) >= 0.9
    assert _rate([a.found and all(f.lower() in a.answer.lower() for f in q["key_facts"]) for q, a in answers]) >= 0.7


def test_unanswerable_questions_say_not_found_instead_of_guessing(indexed):
    items = [q for q in QA if q["type"] == "policy" and not q["answerable"]]
    results = [answer_handbook(q["question"]) for q in items]
    assert _rate([not a.found and a.sources == [] for a in results]) >= 0.75


def test_not_found_message_follows_the_language_of_the_question(indexed):
    assert "contact HR" in answer_handbook("Does the company offer stock options?").answer
    assert "كلّم" in answer_handbook("فيه بدل حضانة؟").answer


def test_similar_roles_are_told_apart(indexed):
    items = [q for q in QA if q["type"] == "job"]
    with SessionLocal() as db:
        ranked = [[j for j, _ in rank_jobs(db, q["question"], k=3)] for q in items]
    assert _rate([r[:1] == [q["expected_job_id"]] for r, q in zip(ranked, items)]) >= 0.6
    assert _rate([q["expected_job_id"] in r for r, q in zip(ranked, items)]) >= 0.9


def test_a_question_about_one_named_job_is_answered_from_that_job_only(indexed):
    answer = answer_policy("What skills are required?", job_id="data_analyst")
    assert answer.found and {s.doc for s in answer.sources} == {"data_analyst.json"}


def test_asking_about_jobs_without_naming_one_names_the_best_match(indexed):
    answer = answer_job_question("Which role needs OpenCV and object detection models such as YOLO?")
    assert answer.found and "Computer Vision" in answer.answer


@pytest.mark.parametrize("question", ["", "؟؟؟", "asdf qwer zxcv"])
def test_nonsense_never_produces_a_made_up_answer(indexed, question):
    assert answer_policy(question).found is False


# ------------------------------------------------------------------ a table is an answer, not a refusal
def _hits_and_vocabulary(question: str):
    with SessionLocal() as db:
        hits = retrieve(db, question, doc_types={"policy"}, k=5)
        known = collection_stems(db, {"policy"}, None)
        known_df = collection_df(db, {"policy"}, None)
    return hits, known, known_df


def test_a_tiered_table_answer_survives_a_model_that_says_not_found(indexed, monkeypatch):
    """The top chunk holds every question term, so a model answering found=false is contradicting the retrieval."""
    question = "How many annual leave days do I get?"
    hits, known, known_df = _hits_and_vocabulary(question)
    assert fully_covered(hits)
    monkeypatch.setattr(answer_module, "_real_llm_configured", lambda: True)
    set_llm(FakeLLM({"GroundedAnswer": {"found": False, "answer": ""}}))
    answer = answer_from_hits(question, hits, known, known_df=known_df)
    assert answer.found
    assert all(fact in answer.answer for fact in ("21 working days", "24 working days", "27 working days"))
    assert answer.sources and answer.sources[0].doc == "02-leave-and-attendance.md"


def test_the_same_leave_question_in_arabic_answers_with_the_same_tiers(indexed, monkeypatch):
    question = "كام يوم اجازة سنوية؟"
    hits, known, known_df = _hits_and_vocabulary(question)
    monkeypatch.setattr(answer_module, "_real_llm_configured", lambda: True)
    set_llm(FakeLLM({"GroundedAnswer": {"found": False, "answer": ""}}))
    answer = answer_from_hits(question, hits, known, known_df=known_df)
    assert answer.found and "24 working days" in answer.answer


def test_a_model_answer_still_wins_when_it_answers(indexed, monkeypatch):
    question = "How many annual leave days do I get?"
    hits, known, known_df = _hits_and_vocabulary(question)
    monkeypatch.setattr(answer_module, "_real_llm_configured", lambda: True)
    set_llm(FakeLLM({"GroundedAnswer": {"found": True, "answer": "Twenty-one to twenty-seven days, by service."}}))
    answer = answer_from_hits(question, hits, known, known_df=known_df)
    assert answer.found and answer.answer == "Twenty-one to twenty-seven days, by service."


def test_a_topic_the_policy_never_covers_is_refused_even_when_the_model_answers(indexed, monkeypatch):
    """The gate is authoritative: a confident model cannot turn an uncovered question into an answer."""
    question = "Do you offer a company car scheme?"
    hits, known, known_df = _hits_and_vocabulary(question)
    assert not fully_covered(hits)
    monkeypatch.setattr(answer_module, "_real_llm_configured", lambda: True)
    set_llm(FakeLLM({"GroundedAnswer": {"found": True, "answer": "Yes, a company car for every employee."}}))
    answer = answer_from_hits(question, hits, known, known_df=known_df)
    assert not answer.found and answer.sources == [] and "contact HR" in answer.answer
