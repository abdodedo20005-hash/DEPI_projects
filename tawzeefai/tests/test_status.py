import pytest

from app.status import TRANSITIONS, can_transition


def test_happy_path():
    path = ["applied", "parsed", "screened", "shortlisted", "interview", "interviewed", "offer"]
    for old, new in zip(path, path[1:]):
        role = "hr" if new == "offer" else "system"
        assert can_transition(old, new, role)[0], (old, new)


def test_no_auto_reject():
    for old in TRANSITIONS:
        assert not can_transition(old, "rejected", "system", "low score")[0]
        assert not can_transition(old, "rejected", "candidate", "x")[0]


def test_rejection_needs_hr_and_reason():
    assert not can_transition("hr_review", "rejected", "hr", "")[0]
    assert not can_transition("hr_review", "rejected", "hr", None)[0]
    assert can_transition("hr_review", "rejected", "hr", "Missing mandatory SQL")[0]


def test_low_score_goes_to_hr_review_not_rejected():
    assert can_transition("screened", "hr_review", "system")[0]
    assert not can_transition("screened", "rejected", "system", "score too low")[0]


def test_hr_review_shortlist_is_hr_only():
    assert not can_transition("hr_review", "shortlisted", "system")[0]
    assert can_transition("hr_review", "shortlisted", "hr")[0]


@pytest.mark.parametrize("old,new", [("applied", "offer"), ("offer", "applied"), ("rejected", "shortlisted"), ("parsed", "interview")])
def test_illegal_jumps(old, new):
    assert not can_transition(old, new, "admin", "x")[0]
