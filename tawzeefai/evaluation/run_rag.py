"""Module C: measure retrieval and answer quality on evaluation/data/qa.json with FOUR retrieval settings (the ablation table).

  vector | hybrid | hybrid_filter | hybrid_filter_rerank      (see app/rag/retrieve.py)
Policy questions: hit@3 (right handbook page in the top 3), citation (first cited page = gold page), key facts (all gold key facts
in the answer), answered (found=True for answerable questions) and not-found accuracy on the unanswerable ones.
Job questions: top-1 / top-3 accuracy of the expected job (the "similar roles" test).
Usage: python -m evaluation.run_rag [--split test|dev]      (tune thresholds on dev only, report test)
"""
import argparse
import json
from datetime import date
from pathlib import Path

from app.config import settings
from app.db import SessionLocal, init_db
from app.rag.answer import COVERAGE_MIN, MISSING_MAX, answer_from_hits, collection_stems, rank_jobs
from app.rag.index import index_all
from app.rag.retrieve import MODES, retrieve
from app.rag.text import normalize
from app.seed import seed_jobs

ROOT = Path(__file__).resolve().parent.parent


def _all_facts_in(answer: str, facts: list[str]) -> bool:
    text = normalize(answer)
    return all(normalize(f) in text for f in facts)


def evaluate(items: list[dict]) -> dict:
    init_db()
    out = {}
    with SessionLocal() as db:
        seed_jobs(db)
        counts = index_all(db)
        known = collection_stems(db, {"handbook"}, None)
        for mode in MODES:
            m = dict(hit3=[], cite=[], facts=[], answered=[], not_found=[], job1=[], job3=[])
            for q in items:
                if q["type"] == "job":
                    ranked = [j for j, _ in rank_jobs(db, q["question"], k=3, mode=mode)]
                    m["job1"].append(bool(ranked) and ranked[0] == q["expected_job_id"])
                    m["job3"].append(q["expected_job_id"] in ranked)
                    continue
                hits = retrieve(db, q["question"], doc_types={"handbook"}, mode=mode, k=5)
                answer = answer_from_hits(q["question"], hits, known, use_llm=False)
                if q["answerable"]:
                    pages = [h.chunk.page for h in hits[:3] if h.chunk.doc_type == "handbook"]
                    m["hit3"].append(q["source_page"] in pages)
                    m["answered"].append(answer.found)
                    m["cite"].append(answer.found and answer.sources[0].page == q["source_page"])
                    m["facts"].append(answer.found and _all_facts_in(answer.answer, q["key_facts"]))
                else:
                    m["not_found"].append(not answer.found)
            rate = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731
            out[mode] = {"hit_at_3": rate(m["hit3"]), "citation_correct": rate(m["cite"]), "key_facts": rate(m["facts"]),
                         "answered": rate(m["answered"]), "not_found_accuracy": rate(m["not_found"]),
                         "job_top1": rate(m["job1"]), "job_top3": rate(m["job3"])}
        out["_counts"] = {"answerable": len(m["hit3"]), "unanswerable": len(m["not_found"]), "job": len(m["job1"]), "chunks": counts}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test")
    args = ap.parse_args()
    items = [q for q in json.loads((ROOT / "evaluation/data/qa.json").read_text(encoding="utf-8")) if q["split"] == args.split]
    result = evaluate(items)
    meta = {"split": args.split, "date": str(date.today()), "embeddings": "fake (hashed bag-of-words)" if settings.fake_embeddings else settings.embedding_model,
            "arabic_support": "lexicon + optional LLM rewrite", "thresholds": {"MISSING_MAX": MISSING_MAX, "COVERAGE_MIN": COVERAGE_MIN},
            "llm_answers": "no (extractive, deterministic)", "n_questions": len(items)}
    (ROOT / "evaluation/results").mkdir(exist_ok=True)
    (ROOT / f"evaluation/results/rag_{args.split}_{date.today()}.json").write_text(
        json.dumps({"meta": meta, "results": result}, indent=2, ensure_ascii=False), encoding="utf-8")
    cols = ["hit_at_3", "citation_correct", "key_facts", "answered", "not_found_accuracy", "job_top1", "job_top3"]
    print(f"split={args.split} questions={len(items)} counts={result['_counts']}")
    print(f"{'setting':22s}" + "".join(f"{c:>20s}" for c in cols))
    for mode in MODES:
        print(f"{mode:22s}" + "".join(f"{str(result[mode][c]):>20s}" for c in cols))


if __name__ == "__main__":
    main()
