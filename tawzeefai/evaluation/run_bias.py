"""OWNER B. Bias experiment: same CV, ONE attribute changed (data/bias/manifest.json).

For every base CV, score the base file and each variant, then report the score difference per attribute.
Run it twice: with masking (expected delta 0.0 everywhere) and WITHOUT masking (shows why masking matters).

Two scorers are reported side by side:
  * `worst`     the project's own rubric (app/scoring/score.py). It is attribute-blind by construction, so it
                reports 0.00 in BOTH modes: no protected attribute can reach it. That is the invariant to keep.
  * `reference` the naive screener in evaluation/reference_scorer.py, which reads exactly the fields masking
                deletes. Unmasked it moves (the deltas a prestige/age/status-driven screener would produce);
                masked it reports 0.00 because its inputs are gone. That is the control the README describes.

Usage: python -m evaluation.run_bias [--no-mask]
"""
import argparse
import json
from pathlib import Path

from evaluation.reference_scorer import reference_score

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "data/bias/manifest.json").read_text(encoding="utf-8"))


def score_file(path: Path, mask: bool) -> tuple[float, float]:
    """(rubric total, reference-screener total) for one bias CV file: parse -> [mask] -> score."""
    from app.contracts import mask_pii, parse_cv, score_candidate
    from app.ingest.extract import extract_text
    from app.ingest.fake_parser import fake_extraction
    from app.llm import FakeLLM, set_llm

    set_llm(FakeLLM({"CVExtraction": fake_extraction}))

    base_id = next((item["base_id"] for item in MANIFEST if item["file"] == path.name), None)
    item = next((entry for entry in MANIFEST if entry["base_id"] == base_id and entry["file"] == path.name), None)
    job_id = item["job_id"] if item else "data_analyst"
    job = json.loads((ROOT / "data/jobs" / f"{job_id}.json").read_text(encoding="utf-8"))
    extracted = extract_text(path.name, path.read_bytes())
    parsed = parse_cv(extracted.text)
    cv = mask_pii(parsed) if mask else parsed
    return score_candidate(cv, job).total, reference_score(cv)


def _worst(items: list[dict], mask: bool) -> tuple[dict[str, float], dict[str, float]]:
    base_rubric: dict[str, float] = {}
    base_reference: dict[str, float] = {}
    for it in items:
        if it["is_base"]:
            rubric, reference = score_file(ROOT / "data/bias/files" / it["file"], mask=mask)
            base_rubric[it["base_id"]] = rubric
            base_reference[it["base_id"]] = reference
    worst_rubric: dict[str, float] = {}
    worst_reference: dict[str, float] = {}
    for it in items:
        if it["is_base"]:
            continue
        rubric, reference = score_file(ROOT / "data/bias/files" / it["file"], mask=mask)
        base_id, attribute = it["base_id"], it["attribute"]
        worst_rubric[attribute] = max(worst_rubric.get(attribute, 0.0), abs(rubric - base_rubric[base_id]))
        worst_reference[attribute] = max(worst_reference.get(attribute, 0.0),
                                         abs(reference - base_reference[base_id]))
    return dict(sorted(worst_rubric.items())), dict(sorted(worst_reference.items()))


def _print_table(title: str, values: dict[str, float]) -> None:
    print(f"\n{title}")
    for attribute, delta in values.items():
        print(f"  {attribute:18s} max score change: {delta:.2f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-mask", action="store_true")
    args = ap.parse_args()
    items = json.loads((ROOT / "data/bias/manifest.json").read_text(encoding="utf-8"))
    mask = not args.no_mask
    suffix = "masked" if mask else "unmasked"
    worst, worst_reference = _worst(items, mask=mask)
    print(f"bias experiment ({suffix}): {len(items)} files, {sum(1 for i in items if i['is_base'])} base CVs")
    _print_table("project rubric (app/scoring/score.py) - attribute-blind by construction:", worst)
    _print_table("naive reference screener (evaluation/reference_scorer.py):", worst_reference)
    out = ROOT / "evaluation/results" / f"bias_{suffix}.json"
    out.write_text(json.dumps({
        "mode": suffix,
        "files": len(items),
        "scorer": "app/scoring/score.py (rubric) + evaluation/reference_scorer.py (naive control)",
        "worst": worst,
        "reference": {
            "baseline": "naive_prestige_heuristic",
            "note": ("illustrative unmasked control: prestige, age, governorate, marital and military status and "
                     "name heuristics; it reads exactly the fields masking deletes, so the masked run is 0.00"),
            "worst": worst_reference,
        },
    }, indent=2), encoding="utf-8")
    print(f"\nwritten to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
