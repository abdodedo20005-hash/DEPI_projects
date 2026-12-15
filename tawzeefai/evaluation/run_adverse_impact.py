"""Adverse-impact summary using the four-fifth rule (X1).

Selection rate = the share of a group's CVs that reach the shortlist threshold. The four-fifth ratio is that
rate divided by the highest rate among the groups being compared; below 0.8 is the usual adverse-impact flag.

The comparison is PAIRED, inside one base CV. The bias set is four base CVs plus variants that change one
attribute, and the four bases score differently (different jobs, different content). Pooling every variant of an
attribute into one group therefore compares different candidates with each other, not the same candidate with one
thing changed, and it reports differences that have nothing to do with the attribute. So: for each base CV, compare
that attribute's values against each other, and report the worst ratio across the four bases.

Reported for both scorers, because the project's rubric is attribute-blind by construction (every ratio 1.0) and the
naive reference screener is what a fairness audit would actually flag:

    python -m evaluation.run_adverse_impact            # prints the tables, writes evaluation/results/adverse_impact_<date>.json
"""
import argparse
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "data/config/scoring_config.json").read_text(encoding="utf-8"))
THRESHOLD = CONFIG["shortlist_threshold"]
MANIFEST = json.loads((ROOT / "data/bias/manifest.json").read_text(encoding="utf-8"))


def four_fifth_ratio(selection_rates: dict[str, float]) -> dict[str, float]:
    if not selection_rates:
        return {}
    maximum = max(selection_rates.values())
    if maximum <= 0:
        return {name: 1.0 for name in selection_rates}
    return {name: round(value / maximum, 4) for name, value in selection_rates.items()}


def summarize_groups(group_scores: dict[str, list[float]]) -> dict[str, dict]:
    rates = {group: mean(scores) for group, scores in group_scores.items()}
    ratios = four_fifth_ratio(rates)
    return {group: {"mean_score": round(rates[group], 4),
                    "four_fifth_ratio": ratios[group]} for group in sorted(rates)}


def _scores(mask: bool, reference: bool) -> dict[str, dict[str, float]]:
    """{base_id: {file: score}} for the base CV and every variant of it."""
    from evaluation.run_bias import score_file

    out: dict[str, dict[str, float]] = defaultdict(dict)
    for item in MANIFEST:
        rubric, naive = score_file(ROOT / "data/bias/files" / item["file"], mask=mask)
        out[item["base_id"]][item["file"]] = naive if reference else rubric
    return out


def _attribute_of(file_name: str) -> tuple[str, str]:
    item = next(entry for entry in MANIFEST if entry["file"] == file_name)
    return item["attribute"], item["value"]


def paired_report(mask: bool, reference: bool) -> dict[str, dict]:
    """Per attribute: the worst four-fifth ratio across the base CVs, and each base's ratio."""
    from evaluation.reference_scorer import BASE

    threshold = BASE if reference else THRESHOLD
    per_attribute: dict[str, dict[str, float]] = defaultdict(dict)
    for base_id, files in _scores(mask=mask, reference=reference).items():
        by_attribute: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for file_name, score in files.items():
            attribute, value = _attribute_of(file_name)
            if attribute == "base":
                continue
            by_attribute[attribute][value].append(1.0 if score >= threshold else 0.0)
        for attribute, values in by_attribute.items():
            rates = {value: sum(flags) / len(flags) for value, flags in values.items()}
            per_attribute[attribute][base_id] = min(four_fifth_ratio(rates).values())
    return {attribute: {"worst_ratio": round(min(bases.values()), 4),
                        "per_base": {base: round(ratio, 4) for base, ratio in sorted(bases.items())}}
            for attribute, bases in sorted(per_attribute.items())}


def _report(label: str, mask: bool, reference: bool) -> dict[str, dict]:
    report = paired_report(mask=mask, reference=reference)
    threshold = "neutral score 50" if reference else f"shortlist threshold {THRESHOLD}"
    print(f"\n{label} ({threshold}; paired inside each base CV)")
    for attribute, data in report.items():
        flag = "  <- below 0.80" if data["worst_ratio"] < 0.8 else ""
        per_base = " ".join(f"{base}={ratio:.2f}" for base, ratio in data["per_base"].items())
        print(f"  {attribute:18s} worst ratio {data['worst_ratio']:.2f}   ({per_base}){flag}")
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true", help="also write evaluation/results/adverse_impact_<date>.json")
    args = ap.parse_args()
    report = {
        "meta": {"date": date.today().isoformat(), "threshold": THRESHOLD,
                 "design": "paired: each attribute's values compared inside one base CV, worst ratio across the 4 bases",
                 "source": "data/bias/manifest.json (60 single-attribute variants of 4 base CVs)"},
        "masked_rubric": _report("project rubric, masked (as shipped)", mask=True, reference=False),
        "unmasked_rubric": _report("project rubric, unmasked", mask=False, reference=False),
        "unmasked_reference": _report("naive reference screener, unmasked (the control)", mask=False, reference=True),
    }
    out = ROOT / "evaluation/results" / f"adverse_impact_{date.today()}.json"
    if args.save:
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nwritten to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
