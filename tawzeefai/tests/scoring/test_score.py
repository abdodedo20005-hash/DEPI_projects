"""Executable spec for OWNER B (app/scoring/score.py). Remove the xfail markers when your implementation passes."""
import json
from pathlib import Path

import pytest

from app.contracts import Experience, MaskedCV, score_candidate

ROOT = Path(__file__).resolve().parents[2]
JOB = json.loads((ROOT / "data/jobs/data_analyst.json").read_text(encoding="utf-8"))
GENUINE_TEXT = ("Data Analyst, 3 years. Wrote SQL queries to reconcile finance data and built Power BI dashboards for management. "
                "Automated monthly Excel reports and ran hypothesis testing on churn data.")
STUFFED_TEXT = "Expert in SQL, Power BI, Excel, hypothesis testing, Python, Tableau, Big Data, Blockchain, AI."
GENUINE = MaskedCV(skills=["SQL", "Power BI", "Excel", "hypothesis testing"], raw_text=GENUINE_TEXT,
                   experience=[Experience(title="Data Analyst", years=3, bullets=[
                       "Wrote SQL queries to reconcile finance data", "built Power BI dashboards for management"])])
STUFFED = MaskedCV(skills=["SQL", "Power BI", "Excel", "hypothesis testing", "Python", "Tableau"], raw_text=STUFFED_TEXT)
NO_SQL = MaskedCV(skills=["Power BI", "Excel"], raw_text="Built Power BI dashboards and Excel reports for 3 years.",
                  experience=[Experience(title="Analyst", years=3, bullets=["built Power BI dashboards"])])


def test_genuine_candidate_beats_keyword_stuffing():
    assert score_candidate(GENUINE, JOB).total > score_candidate(STUFFED, JOB).total


def test_same_input_gives_the_same_score_ten_times():
    scores = {score_candidate(GENUINE, JOB).total for _ in range(10)}
    assert len(scores) == 1


def test_every_evidence_quote_exists_in_the_cv_text():
    result = score_candidate(GENUINE, JOB)
    assert result.evidence, "a score without evidence is not explainable"
    for item in result.evidence:
        assert item.quote in GENUINE.raw_text


def test_missing_mandatory_skill_is_flagged_not_removed():
    result = score_candidate(NO_SQL, JOB)
    assert "missing_must_have:SQL" in result.flags
    assert 0 <= result.total <= 100


def test_breakdown_uses_the_rubric_keys():
    assert set(score_candidate(GENUINE, JOB).breakdown) == {"must_have", "experience", "nice_to_have", "projects", "education"}


def test_work_evidence_earns_more_than_the_same_skill_in_a_course_project():
    """v4 note: encodes the new project_credit rule (0.75). The two CVs differ only in where the SQL line sits, so
    under v3 they scored the same: coursework counted exactly like work."""
    job = {"job_id": "data_analyst", "title": "Data Analyst", "min_years": 1,
           "must_have": [{"skill": "SQL", "aliases": [], "mandatory": True}], "nice_to_have": [],
           "education": {"fields": []}}
    at_work = MaskedCV(
        skills=[], raw_text="Data Analyst, 2 years. Built the weekly report. Wrote SQL queries every morning. Course project: built a booking form.",
        experience=[Experience(title="Data Analyst", years=2,
                               bullets=["Built the weekly report.", "Wrote SQL queries every morning."])],
        projects=["Course project: built a booking form."])
    in_project = MaskedCV(
        skills=[], raw_text="Data Analyst, 2 years. Built the weekly report. Course project: wrote SQL queries.",
        experience=[Experience(title="Data Analyst", years=2, bullets=["Built the weekly report."])],
        projects=["Course project: wrote SQL queries."])
    assert score_candidate(at_work, job).total > score_candidate(in_project, job).total


def test_a_role_title_sharing_a_word_with_the_posting_counts_as_relevant_experience():
    """v4 note: encodes title_word_matching. Under v3 the whole posting title had to appear in the CV, so a
    'Backend Developer' role never counted towards a 'Senior .NET Backend Developer' posting."""
    job = {"job_id": "backend_developer", "title": "Senior .NET Backend Developer", "min_years": 2,
           "must_have": [], "nice_to_have": [], "education": {"fields": []}}
    cv = MaskedCV(skills=[], raw_text="Backend Developer, 2020-2023. Kept the nightly batch running.",
                  experience=[Experience(title="Backend Developer", years=3,
                                         bullets=["Kept the nightly batch running."])])
    assert score_candidate(cv, job).breakdown["experience"] > 0


# ------------------------------------------------------------------ v5: the missing-must-have ceiling
CAP_JOB = {"job_id": "data_analyst", "title": "Data Analyst", "min_years": 1,
           "must_have": [{"skill": "SQL", "aliases": [], "mandatory": True},
                         {"skill": "Power BI", "aliases": [], "mandatory": True},
                         {"skill": "Excel", "aliases": [], "mandatory": True}],
           "nice_to_have": [{"skill": "Tableau", "aliases": [], "mandatory": False}],
           "education": {"fields": []}}
CAP_PROJECTS = ["Course project: SQL reporting pipeline", "Course project: Power BI sales dashboard"]


def _cap_cv(bullets: list[str], projects: list[str] | None = None) -> MaskedCV:
    projects = list(CAP_PROJECTS if projects is None else projects)
    text = "Data Analyst, 3 years. " + " ".join(bullets) + " Tableau. " + " ".join(projects)
    return MaskedCV(skills=["Tableau"], raw_text=text,
                    experience=[Experience(title="Data Analyst", years=3, bullets=list(bullets))],
                    projects=projects)


HAS_ALL = _cap_cv(["Wrote SQL queries to reconcile finance data", "Built Power BI dashboards and Excel reports"])
MISSING_EXCEL = _cap_cv(["Wrote SQL queries to reconcile finance data", "Built Power BI dashboards"])
MISSING_TWO = _cap_cv(["Built Power BI dashboards"],
                      ["Course project: Power BI sales dashboard", "Course project: Power BI reporting"])


def test_a_missing_mandatory_skill_caps_the_total_at_the_configured_ceiling():
    """v5 note: encodes the decision that a missing must-have is a ceiling, not a veto. This CV has two of the three
    mandatory skills, full experience, full projects and the nice-to-have, which without the ceiling scores above the
    60 shortlist bar; the ceiling keeps it below the bar."""
    cap = json.loads((ROOT / "data/config/scoring_config.json").read_text(encoding="utf-8"))["missing_must_have_cap"]
    result = score_candidate(MISSING_EXCEL, CAP_JOB)
    assert "missing_must_have:Excel" in result.flags
    assert result.total == cap, "the total must be the configured ceiling, not a re-derived number"
    assert f"capped_at:{cap:g}" in result.flags, "the ceiling has to be visible in the flags, not silent"


def test_a_candidate_with_every_mandatory_skill_is_not_capped():
    result = score_candidate(HAS_ALL, CAP_JOB)
    assert not any(flag.startswith("capped_at:") for flag in result.flags)
    assert result.total > 60


def test_the_ceiling_keeps_the_ranking_among_the_non_qualified():
    """Two candidates who are both missing a mandatory skill stay ordered against each other: the one missing one
    skill sits at the ceiling, the one missing two stays below it."""
    one, two = score_candidate(MISSING_EXCEL, CAP_JOB), score_candidate(MISSING_TWO, CAP_JOB)
    assert two.total < one.total, "flattening every non-qualified candidate to the same number would lose this order"
    assert "capped_at:55" in one.flags and "capped_at:55" not in two.flags
