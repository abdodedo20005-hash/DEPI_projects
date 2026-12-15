"""Module A: measure parser quality against the planted ground truth. Needs a REAL LLM (LLM_PROVIDER != fake).

For every core CV (72 of them): extract text -> parse_cv -> compare with `ground_truth` in data/cvs/meta/*.json.
Reports skill recall/precision (case-insensitive), relevant-years error and education-field accuracy, and reports them
per pool as well as overall: the prompt was tuned on the dev pool, so the test pool is the number to quote.
Usage: python -m evaluation.run_parse [--limit 10]
"""
import argparse
import json
import sys
from pathlib import Path

from app.config import settings
from app.ingest.extract import extract_text
from app.ingest.parse import parse_cv
from app.llm import RateLimitError

ROOT = Path(__file__).resolve().parent.parent


def norm(skills):
    return {s.strip().lower() for s in skills if s and s.strip()}


def _summarise(rows: list[dict]) -> dict:
    """The same four numbers for any subset of rows, so a pool and the whole run are computed the same way."""
    n = max(1, len(rows))
    return dict(cvs=len(rows), skill_recall=round(sum(r["recall"] for r in rows) / n, 3),
                skill_precision=round(sum(r["precision"] for r in rows) / n, 3),
                mean_years_error=round(sum(r["years_error"] for r in rows) / n, 2),
                education_field_accuracy=round(sum(r["field_ok"] for r in rows) / n, 3))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    if settings.llm_provider == "fake" and not settings.llm_providers:
        print("Configure a real LLM in .env first (LLM_PROVIDERS=groq,gemini is free). The fake parser is not a real measurement.")
        return 2
    if not settings.llm_cache_dir:
        print("Tip: set LLM_CACHE_DIR=.llm_cache so progress is kept if a free daily quota runs out (run again tomorrow).")
    rows = []
    metas = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "data/cvs/meta").glob("*.json"))]
    metas = [m for m in metas if m["quality_label"] != "injection"]
    for meta in metas[: args.limit or None]:
        content = (ROOT / "data/cvs/files" / meta["file"]).read_bytes()
        try:
            cv = parse_cv(extract_text(meta["file"], content).text)
        except RateLimitError as exc:
            print(f"Quota exhausted after {len(rows)} CVs ({str(exc)[:120]}). Run the same command again later: cached CVs are free.")
            break
        gt = meta["ground_truth"]
        truth, got = norm(gt["listed_skills"]), norm(cv.skills)
        hit = truth & got
        years = sum(e.years or 0 for e in cv.experience)
        rows.append(dict(cv_id=meta["cv_id"], pool=meta.get("pool", "unknown"),
                         recall=len(hit) / max(1, len(truth)), precision=len(hit) / max(1, len(got)),
                         years_error=abs(years - (gt["relevant_years"] + (4 if meta["quality_label"] == "career_changer" else 0))),
                         field_ok=bool(cv.education) and gt["education_field"].lower() in cv.education[0].field.lower()))
    summary = _summarise(rows)
    pools = {pool: _summarise([r for r in rows if r["pool"] == pool]) for pool in sorted({r["pool"] for r in rows})}
    out = ROOT / "evaluation/results/parse_latest.json"
    out.write_text(json.dumps(dict(summary=summary, pools=pools, rows=rows), indent=2), encoding="utf-8")
    print(json.dumps(dict(summary=summary, pools=pools), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
