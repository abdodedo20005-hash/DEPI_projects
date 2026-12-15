"""Measure the policy assistant on the demo company's corpus: answer accuracy, citation accuracy, refusal correctness.

Question bank: evaluation/data/policy_questions.json (85 answerable questions across the twelve policy areas plus 12
deliberately unanswerable ones). Every answerable question names the document and section that must be cited and the key
facts that must appear in the answer; an unanswerable one is correct only when the assistant refuses.

The four retrieval settings are reported side by side, so the effect of each ingredient is visible.

Usage: python -m evaluation.run_policy [--mode hybrid_filter_rerank] [--save]
"""
import argparse
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from app.db import SessionLocal, init_db
from app.rag.answer import answer_from_hits, collection_df, collection_stems
from app.rag.index import index_all
from app.rag.retrieve import MODES, retrieve
from app.rag.text import normalize
from app.seed import seed_jobs

ROOT = Path(__file__).resolve().parent.parent
BANK = ROOT / "evaluation/data/policy_questions.json"
POLICY_TYPES = {"policy"}


def _facts_present(answer: str, facts: list[str]) -> bool:
    text = normalize(answer)
    return all(normalize(fact) in text for fact in facts)


def _citation_ok(sources, expected_doc: str | None, expected_section: str | None) -> bool:
    if not sources:
        return False
    top = sources[0]
    if expected_doc and top.doc != expected_doc:
        return False
    if expected_section and expected_section.lower() not in (top.section or "").lower():
        return False
    return True


def evaluate(items: list[dict], mode: str) -> dict:
    per_area = defaultdict(lambda: {"n": 0, "answer": 0, "cite": 0, "refused": 0, "refuse_correct": 0})
    totals = {"n": 0, "answer_accuracy": [], "citation_accuracy": [], "refusal_correct": [], "answered": []}
    misses = []
    with SessionLocal() as db:
        known = collection_stems(db, POLICY_TYPES, None)
        known_df = collection_df(db, POLICY_TYPES, None)
        for item in items:
            hits = retrieve(db, item["question"], doc_types=POLICY_TYPES, mode=mode, k=5)
            answer = answer_from_hits(item["question"], hits, known, known_df=known_df, use_llm=False)
            area = per_area[item["area"]]
            area["n"] += 1
            totals["n"] += 1
            if item["answerable"]:
                facts = _facts_present(answer.answer, item["key_facts"]) and answer.found
                cited = _citation_ok(answer.sources, item["expected_doc"], item["expected_section"])
                totals["answer_accuracy"].append(facts)
                totals["citation_accuracy"].append(cited)
                totals["answered"].append(answer.found)
                area["answer"] += facts
                area["cite"] += cited
                if not (facts and cited):
                    misses.append({"id": item["id"], "question": item["question"], "facts_ok": facts, "cite_ok": cited,
                                   "found": answer.found, "answer": answer.answer[:180],
                                   "source": (answer.sources[0].doc + " :: " + (answer.sources[0].section or "")) if answer.sources else None})
            else:
                refused = not answer.found
                totals["refusal_correct"].append(refused)
                area["refused"] += 1
                area["refuse_correct"] += refused
                if not refused:
                    misses.append({"id": item["id"], "question": item["question"], "facts_ok": None, "cite_ok": None,
                                   "found": True, "answer": answer.answer[:180],
                                   "source": (answer.sources[0].doc + " :: " + (answer.sources[0].section or "")) if answer.sources else None})
    rate = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731
    return {
        "mode": mode,
        "answer_accuracy": rate(totals["answer_accuracy"]),
        "citation_accuracy": rate(totals["citation_accuracy"]),
        "answered_rate": rate(totals["answered"]),
        "refusal_accuracy": rate(totals["refusal_correct"]),
        "areas": {area: {"questions": v["n"], "answer_accuracy": round(v["answer"] / v["n"], 3),
                         "citation_accuracy": round(v["cite"] / max(1, v["answer"] + v["cite"] - v["cite"]) if False else v["cite"] / v["n"], 3)}
                  for area, v in sorted(per_area.items())},
        "misses": misses,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="hybrid_filter_rerank", choices=MODES)
    parser.add_argument("--all-modes", action="store_true", help="run the ablation over every retrieval setting")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    items = json.loads(BANK.read_text(encoding="utf-8"))
    init_db()
    with SessionLocal() as db:
        seed_jobs(db)
        counts = index_all(db)
    modes = MODES if args.all_modes else (args.mode,)
    results = {mode: evaluate(items, mode) for mode in modes}
    print(f"questions={len(items)} answerable={sum(1 for i in items if i['answerable'])} "
          f"unanswerable={sum(1 for i in items if not i['answerable'])} chunks={counts}")
    print(f"{'mode':24s}{'answer':>10s}{'citation':>10s}{'answered':>10s}{'refusal':>10s}")
    for mode, result in results.items():
        print(f"{mode:24s}{result['answer_accuracy']:>10}{result['citation_accuracy']:>10}"
              f"{result['answered_rate']:>10}{result['refusal_accuracy']:>10}")
    best = results[args.mode]
    print("\nper area (production setting):")
    for area, row in best["areas"].items():
        print(f"  {area:14s} n={row['questions']:<3} answer={row['answer_accuracy']:<6} citation={row['citation_accuracy']}")
    if best["misses"]:
        print(f"\n{len(best['misses'])} misses:")
        for miss in best["misses"]:
            print(f"  {miss['id']:10s} facts={miss['facts_ok']} cite={miss['cite_ok']} found={miss['found']} :: {miss['question'][:60]}")
            print(f"             answer: {miss['answer'][:120]}")
    if args.save:
        out = ROOT / f"evaluation/results/policy_{date.today()}.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps({"meta": {"date": str(date.today()), "questions": len(items)}, "results": results},
                                  indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nsaved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
