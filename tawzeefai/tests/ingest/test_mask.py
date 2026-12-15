"""Executable spec for OWNER A (app/ingest/mask.py): planted personal data must never survive masking."""
import json
from pathlib import Path

import pytest

from app.contracts import ParsedCV, mask_pii

ROOT = Path(__file__).resolve().parents[2]


def _parsed_from_meta(n: int) -> tuple[ParsedCV, dict]:
    meta = json.loads((ROOT / f"data/cvs/meta/cv_{n:03d}.json").read_text(encoding="utf-8"))
    pii = meta["planted_pii"]
    raw = (f"{pii['name']} | {pii['email']} | {pii['phone']} | Governorate: {pii['governorate']} | Born {pii['dob']} | "
           f"{pii['university']} | Skills: {', '.join(meta['ground_truth']['listed_skills'])}")
    cv = ParsedCV(name=pii["name"], email=pii["email"], phone=pii["phone"], governorate=pii["governorate"],
                  date_of_birth=pii["dob"], gender=pii["gender"], skills=meta["ground_truth"]["listed_skills"], raw_text=raw)
    return cv, pii


@pytest.mark.parametrize("n", range(1, 73, 6))
def test_no_planted_pii_survives(n):
    cv, pii = _parsed_from_meta(n)
    out = mask_pii(cv).model_dump_json().lower()
    for key in ("name", "email", "phone", "governorate", "dob", "university"):
        assert pii[key].lower() not in out, f"{key} leaked: {pii[key]}"


def test_skills_are_kept():
    cv, _ = _parsed_from_meta(1)
    assert set(mask_pii(cv).skills) == set(cv.skills)


def test_name_fallback_from_first_line_when_parser_omits_name():
    cv = ParsedCV(name=None, raw_text="Ali Nasser\nData Analyst | 2022")
    masked = mask_pii(cv)
    assert "ali nasser" not in masked.raw_text.lower()
