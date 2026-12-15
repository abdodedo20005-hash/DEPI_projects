"""How well does the policy assistant answer questions the way people actually type them?

`python manage.py eval-policy` runs this. Every question in evaluation/data/policy_paraphrases.json goes through the
production path (`app.rag.answer.answer_policy`) and is checked against the document and section that must answer it:
twelve policy areas, English and Egyptian Arabic, several phrasings each, plus the questions the corpus never covers,
which must still be refused with no source.

A positive passes when the answer is found, it cites the expected document, it cites the expected section, and it carries
the expected facts. A negative passes when the assistant refuses and cites nothing: a confident answer to a question the
policy does not cover is the failure this set exists to catch.

Usage: python -m evaluation.run_policy_paraphrases [--topic leave] [--lang ar] [--id leave-ar-1] [--save]
"""
import argparse
import json
import sys
from collections import OrderedDict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / "evaluation/data/policy_paraphrases.json"
RESULTS = ROOT / "evaluation/results"


def _sections(answer) -> list[str]:
    return [source.section or "" for source in answer.sources]


def check(question: dict, answer) -> tuple[bool, str]:
    """(passed, why) for one question against the answer the assistant gave."""
    if not question["answerable"]:
        if answer.found:
            return False, f"answered a question the policy does not cover: {answer.answer[:70]}"
        return True, "refused, as it should"

    if not answer.found:
        return False, "refused an answerable question"
    docs = [source.doc for source in answer.sources]
    if question["doc"] not in docs:
        return False, f"cited {', '.join(sorted(set(docs))) or 'nothing'} instead of {question['doc']}"
    sections = _sections(answer)
    if not any(wanted in section for section in sections for wanted in question["sections"]):
        return False, f"cited {sections[0] or 'no section'} instead of {question['sections'][0]}"
    missing = [fact for fact in question["facts"] if fact.lower() not in answer.answer.lower()]
    if missing:
        return False, f"the answer is missing {missing[0]!r}"
    return True, sections[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="", help="only one policy area, e.g. leave")
    ap.add_argument("--lang", default="", choices=["", "en", "ar"], help="only one language")
    ap.add_argument("--id", default="", help="only one question id, e.g. leave-ar-1")
    ap.add_argument("--save", action="store_true", help="write evaluation/results/policy_paraphrases_<date>.json")
    ap.add_argument("--quiet", action="store_true", help="only the summary")
    args = ap.parse_args()

    from app.db import SessionLocal, init_db
    from app.rag.answer import answer_policy
    from app.rag.index import ensure_index

    init_db()
    with SessionLocal() as db:  # a fresh database has no chunks yet: build the index once
        ensure_index(db)

    data = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    questions = [q for q in data["questions"]
                 if (not args.topic or q["topic"] == args.topic)
                 and (not args.lang or q["lang"] == args.lang)
                 and (not args.id or q["id"] == args.id)]
    if not questions:
        print("No question matches those filters.")
        return 2

    rows, by_topic = [], OrderedDict()
    for question in questions:
        answer = answer_policy(question["question"])
        passed, why = check(question, answer)
        rows.append(dict(**{k: question[k] for k in ("id", "topic", "lang", "question", "answerable")},
                         passed=passed, why=why, answer=answer.answer, sources=_sections(answer)))
        topic = by_topic.setdefault(question["topic"], {"passed": 0, "total": 0})
        topic["passed"] += int(passed)
        topic["total"] += 1
        if not args.quiet:
            mark = "PASS" if passed else "FAIL"
            print(f"{mark} {question['id']:<14} [{question['lang']}] {question['question']}")
            print(f"     {why}")

    positives = [r for r in rows if r["answerable"]]
    negatives = [r for r in rows if not r["answerable"]]
    hit = sum(r["passed"] for r in positives)
    refused = sum(r["passed"] for r in negatives)
    print("\nPer topic:")
    for topic, counts in by_topic.items():
        print(f"  {topic:<12} {counts['passed']}/{counts['total']}")
    print("\nPer language:")
    for lang in ("en", "ar"):
        subset = [r for r in rows if r["lang"] == lang]
        if subset:
            print(f"  {lang}  {sum(r['passed'] for r in subset)}/{len(subset)}")
    print(f"\nAnswered correctly: {hit}/{len(positives)}" if positives else "")
    print(f"Refused correctly:  {refused}/{len(negatives)}" if negatives else "")
    print(f"Total:              {sum(r['passed'] for r in rows)}/{len(rows)}")
    leaked = [r for r in negatives if not r["passed"]]
    if leaked:
        print("\nA question the policy does not cover was answered: " + ", ".join(r["id"] for r in leaked))

    if args.save:
        RESULTS.mkdir(parents=True, exist_ok=True)
        out = RESULTS / f"policy_paraphrases_{date.today()}.json"
        out.write_text(json.dumps(dict(meta=dict(date=str(date.today()), questions=len(rows)),
                                       by_topic=by_topic, rows=rows), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"saved {out.relative_to(ROOT)}")
    return 1 if leaked else 0


if __name__ == "__main__":
    sys.exit(main())
