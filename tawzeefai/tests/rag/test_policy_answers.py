"""Quality gate for the employee policy assistant.

The floors sit a little below the measured numbers (evaluation/run_policy.py is the report); they exist so a retrieval or
answering change that makes the assistant worse fails the suite instead of shipping quietly.
"""
import json
from pathlib import Path

from app.contracts import answer_policy

ROOT = Path(__file__).resolve().parents[2]
BANK = json.loads((ROOT / "evaluation/data/policy_questions.json").read_text(encoding="utf-8"))
ANSWERABLE = [item for item in BANK if item["answerable"]]
UNANSWERABLE = [item for item in BANK if not item["answerable"]]


def _facts_in(answer: str, item: dict) -> bool:
    text = answer.lower()
    return all(fact.lower() in text for fact in item["key_facts"])


def _cited(answer, item: dict) -> bool:
    return bool(answer.sources) and answer.sources[0].doc == item["expected_doc"]


def test_sampled_questions_are_answered_from_the_right_document(indexed):
    misses = []
    for item in ANSWERABLE[::6]:
        answer = answer_policy(item["question"])
        if not (answer.found and _cited(answer, item) and _facts_in(answer.answer, item)):
            misses.append(f"{item['id']}: {item['question']} -> {answer.answer[:120]}")
    # floor a little below the measured rate; the point is to catch a regression, not to pin one number
    assert len(misses) / len(ANSWERABLE[::6]) <= 0.3, "\n".join(misses)


def test_questions_outside_the_policy_refuse_cleanly(indexed):
    answered = []
    for item in UNANSWERABLE:
        answer = answer_policy(item["question"])
        if answer.found or answer.sources:
            answered.append(f"{item['id']}: {item['question']} -> {answer.answer[:120]}")
    assert not answered, "\n".join(answered)


def test_the_bank_quality_gate(indexed):
    answered = [answer_policy(item["question"]) for item in ANSWERABLE]
    refusals = [answer_policy(item["question"]) for item in UNANSWERABLE]
    accuracy = sum(a.found and _cited(a, item) and _facts_in(a.answer, item) for a, item in zip(answered, ANSWERABLE)) / len(ANSWERABLE)
    citation = sum(a.found and _cited(a, item) for a, item in zip(answered, ANSWERABLE)) / len(ANSWERABLE)
    refusal = sum(not a.found for a in refusals) / len(UNANSWERABLE)
    assert accuracy >= 0.70, f"answer accuracy {accuracy:.3f}"
    assert citation >= 0.70, f"citation accuracy {citation:.3f}"
    assert refusal >= 0.80, f"refusal accuracy {refusal:.3f}"
