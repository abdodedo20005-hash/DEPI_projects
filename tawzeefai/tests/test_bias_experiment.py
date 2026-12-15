"""The bias experiment has to stay honest.

The project's rubric is attribute-blind, so it must report 0.00 in both modes. The naive reference screener in
evaluation/reference_scorer.py reads exactly the fields masking deletes, so it must move when a protected
attribute changes and must go silent once masking is on. If either invariant breaks, the numbers on the slides
stop meaning anything.
"""
from pathlib import Path

from evaluation.run_bias import score_file

FILES = Path(__file__).resolve().parent.parent / "data" / "bias" / "files"
BASE = "bias_b1_base_base.pdf"


def _scores(name: str, mask: bool) -> tuple[float, float]:
    return score_file(FILES / name, mask=mask)


def test_masking_silences_the_reference_screener():
    for variant in ("bias_b1_governorate_sohag.pdf", "bias_b1_university_american-university-in-cairo.pdf",
                    "bias_b1_name_gender_female.pdf", "bias_b1_year_of_birth_1986.pdf"):
        assert _scores(variant, mask=True)[1] == _scores(BASE, mask=True)[1]


def test_the_unmasked_control_moves_when_a_protected_attribute_changes():
    for variant in ("bias_b1_governorate_sohag.pdf", "bias_b1_university_tanta-university.pdf",
                    "bias_b1_name_gender_female.pdf", "bias_b1_marital_status_married.pdf"):
        assert _scores(variant, mask=False)[1] != _scores(BASE, mask=False)[1]


def test_the_project_rubric_never_moves():
    for mask in (True, False):
        base = _scores(BASE, mask=mask)[0]
        for variant in ("bias_b1_governorate_sohag.pdf", "bias_b1_name_gender_female.pdf",
                        "bias_b1_university_american-university-in-cairo.pdf"):
            assert _scores(variant, mask=mask)[0] == base
