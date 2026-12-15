"""Integration: real generated CVs (PDF, DOCX, Arabic, English, two-column) -> extract -> ideal parse -> mask.
No planted personal value may survive anywhere in the masked output."""
import pytest

from app.contracts import ParsedCV, mask_pii
from app.ingest.extract import extract_text
from tests.ingest.conftest import cv_bytes, ideal_extraction, load_meta

KEYS = ("name", "email", "phone", "governorate", "dob", "university")


@pytest.mark.parametrize("n", range(1, 76))
def test_no_planted_pii_survives_in_real_files(n):
    meta = load_meta(n)
    text = extract_text(meta["file"], cv_bytes(meta)).text
    masked = mask_pii(ParsedCV(**ideal_extraction(meta), raw_text=text))
    out = masked.model_dump_json().lower()
    for key in KEYS:
        value = meta["planted_pii"][key]
        assert value.lower() not in out, f"cv_{n:03d}: {key} leaked: {value}"
    for label in ("marital status", "military service", "date of birth", "governorate", "nationality", "الحالة الاجتماعية", "تاريخ الميلاد"):
        assert label not in out, f"cv_{n:03d}: label line survived: {label}"


def test_useful_content_survives_masking():
    meta = load_meta(5)
    text = extract_text(meta["file"], cv_bytes(meta)).text
    masked = mask_pii(ParsedCV(**ideal_extraction(meta), raw_text=text))
    assert set(masked.skills) == set(meta["ground_truth"]["listed_skills"])
    assert masked.education[0].field == meta["ground_truth"]["education_field"]
    assert masked.education[0].institution == "" and masked.education[0].year is None
    assert "Experience" in masked.raw_text or "experience" in masked.raw_text.lower()


def test_masking_does_not_change_the_job_relevant_text():
    meta = load_meta(1)
    text = extract_text(meta["file"], cv_bytes(meta)).text
    masked = mask_pii(ParsedCV(**ideal_extraction(meta), raw_text=text)).raw_text
    for skill in meta["ground_truth"]["evidence_skills"][:2]:
        assert skill in masked


def test_graduation_years_are_removed_from_education_lines():
    meta = load_meta(5)
    text = extract_text(meta["file"], cv_bytes(meta)).text
    assert "2022" in text  # the CV really contains a graduation year
    masked = mask_pii(ParsedCV(**ideal_extraction(meta), raw_text=text)).raw_text
    education_lines = [line for line in masked.splitlines() if "Bachelor" in line]
    assert education_lines and all("2022" not in line for line in education_lines)
