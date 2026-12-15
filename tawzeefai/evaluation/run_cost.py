"""X4: cost and latency per CV, recorded so the evaluation page can show them.

For each CV: extract text -> parse (real LLM when one is configured, fake parser otherwise) -> mask -> score, timing every
stage. Tokens are ESTIMATED from character counts (the LLM wrapper does not report provider usage), and the money column
is that estimate at ASSUMED_PRICE_PER_MILLION_TOKENS, so it is an order-of-magnitude figure to edit, not an invoice.

Usage: python -m evaluation.run_cost [--limit 20] [--job data_analyst]
Writes evaluation/results/cost_latency_<date>.json.
"""
import argparse
import json
import statistics
import time
from datetime import date
from pathlib import Path

from app.config import settings
from app.contracts import mask_pii, score_candidate
from app.ingest.extract import extract_text
from app.ingest.parse import parse_cv

ROOT = Path(__file__).resolve().parent.parent
ASSUMED_PRICE_PER_MILLION_TOKENS = 0.10  # USD: edit to your provider's rate; the estimate moves linearly with it
CHARS_PER_TOKEN = 4.0


def _estimate_tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN)


def measure(limit: int = 20, job_id: str = "data_analyst") -> dict:
    job = json.loads((ROOT / "data/jobs" / f"{job_id}.json").read_text(encoding="utf-8"))
    metas = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "data/cvs/meta").glob("*.json"))]
    rows = []
    for meta in metas[: limit or None]:
        path = ROOT / "data/cvs/files" / meta["file"]
        content = path.read_bytes()
        started = time.perf_counter()
        extracted = extract_text(meta["file"], content)
        extract_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        parsed = parse_cv(extracted.text)
        parse_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        masked = mask_pii(parsed)
        mask_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        score = score_candidate(masked, job)
        score_ms = (time.perf_counter() - started) * 1000
        tokens = _estimate_tokens(extracted.text) + _estimate_tokens(json.dumps(parsed.model_dump(), ensure_ascii=False))
        rows.append({
            "cv": meta["file"],
            "total_ms": round(extract_ms + parse_ms + mask_ms + score_ms, 1),
            "est_tokens": tokens,
            "est_cost_usd": round(tokens / 1_000_000 * ASSUMED_PRICE_PER_MILLION_TOKENS, 6),
            "score": score.total,
            "extract_ms": round(extract_ms, 1),
            "parse_ms": round(parse_ms, 1),
            "mask_ms": round(mask_ms, 1),
            "score_ms": round(score_ms, 1),
        })
    totals = sorted(row["total_ms"] for row in rows)
    summary = {
        "cvs": len(rows),
        "median_ms": round(statistics.median(totals), 1) if totals else None,
        "p95_ms": round(totals[int(0.95 * (len(totals) - 1))], 1) if totals else None,
        "max_ms": round(max(totals), 1) if totals else None,
        "mean_est_tokens": round(sum(row["est_tokens"] for row in rows) / len(rows), 1) if rows else None,
        "total_est_cost_usd": round(sum(row["est_cost_usd"] for row in rows), 6),
        "assumed_price_per_million_tokens_usd": ASSUMED_PRICE_PER_MILLION_TOKENS,
        "provider": settings.llm_provider if not settings.llm_providers else settings.llm_providers,
        "parser": "fake (hashed parser)" if settings.llm_provider == "fake" and not settings.llm_providers else "real LLM",
    }
    return {"meta": {"date": str(date.today()), "job_id": job_id, "estimate": "tokens from characters / 4; cost at the assumed rate above"},
            "summary": summary, "results": rows}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--job", default="data_analyst")
    args = ap.parse_args()
    payload = measure(args.limit, args.job)
    out = ROOT / "evaluation/results" / f"cost_latency_{date.today()}.json"
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = payload["summary"]
    print(f"{summary['cvs']} CVs | median {summary['median_ms']} ms | p95 {summary['p95_ms']} ms | "
          f"mean ~{summary['mean_est_tokens']} tokens | total est. ${summary['total_est_cost_usd']} "
          f"at ${ASSUMED_PRICE_PER_MILLION_TOKENS}/1M ({summary['parser']})")
    print(f"written to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
