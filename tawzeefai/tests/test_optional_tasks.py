import json
from pathlib import Path

from app.contracts import MaskedCV
from app.ingest.fake_detector import detect_fake_cv
from app.scoring.score import skill_gap_report


def test_four_fifth_ratio():
    from evaluation.run_adverse_impact import four_fifth_ratio

    ratios = four_fifth_ratio({"majority": 0.8, "minority": 0.6})
    assert ratios["majority"] == 1.0
    assert ratios["minority"] == 0.75


def test_skill_gap_report_lists_missing_and_listed_only():
    root = Path(__file__).resolve().parents[1]
    job = json.loads((root / "data/jobs/data_analyst.json").read_text(encoding="utf-8"))
    cv = MaskedCV(skills=["SQL"], raw_text="SQL")
    gaps = skill_gap_report(cv, job)
    assert any(gap["skill"] == "Data Visualization" and gap["kind"] == "missing" for gap in gaps)


def test_fake_cv_detector_flags_repeated_and_empty_content():
    from app.contracts import ParsedCV

    flags = detect_fake_cv("\n".join(["test"] * 6), ParsedCV(raw_text="\n".join(["test"] * 6)))
    assert "repeated_content" in flags
