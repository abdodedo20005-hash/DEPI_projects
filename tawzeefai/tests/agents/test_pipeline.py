"""Orchestrator: parsed application -> scored -> shortlisted or hr_review. It must NEVER reject."""
import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

import app.agents.graph as graph_module
from app.agents.graph import PipelineError, run_application_pipeline
from app.ingest.service import ingest_cv
from app.models import Application, AuditLog, CandidateProfile, Score, StatusHistory, User

ROOT = Path(__file__).resolve().parents[2]


def _meta(n: int) -> dict:
    return json.loads((ROOT / f"data/cvs/meta/cv_{n:03d}.json").read_text(encoding="utf-8"))


def _parsed_application(db, n: int, email: str | None = None, flags: list[str] | None = None) -> Application:
    """A candidate + an application for CV n that went through validate -> parse -> mask (status 'parsed')."""
    meta = _meta(n)
    user = User(email=email or f"c{n}@bulk.example.com", hashed_password="x", full_name="Candidate", role="candidate")
    db.add(user)
    db.flush()
    app = Application(candidate_id=user.id, job_id=meta["target_job"], status="applied")
    db.add(app)
    db.commit()
    content = (ROOT / "data/cvs/files" / meta["file"]).read_bytes()
    profile = ingest_cv(db, app, user, meta["file"], content)
    assert profile.parse_status == "parsed" and app.status == "parsed"
    if flags:
        profile.flags = sorted(set((profile.flags or []) + flags))
        db.commit()
    return app


def _history(db, app_id: int) -> list[str]:
    return [h.status for h in db.scalars(select(StatusHistory).where(StatusHistory.application_id == app_id)
                                         .order_by(StatusHistory.id))]


def test_a_strong_cv_is_shortlisted_with_a_full_audit_trail(db):
    app = _parsed_application(db, 17)  # strong data scientist
    assert run_application_pipeline(db, app.id) == "shortlisted"
    assert _history(db, app.id) == ["parsed", "screened", "shortlisted"]  # (the API adds the first "applied" row)
    score = db.scalar(select(Score).where(Score.application_id == app.id))
    assert score.total >= 60 and score.evidence and score.config_version == 2
    event = db.scalar(select(AuditLog).where(AuditLog.action == "application_screened"))
    assert event.actor_role == "system" and event.details["route"] == "shortlisted" and event.details["total"] == score.total
    assert "@" not in json.dumps(event.details)  # no personal data in the audit log


def test_a_low_score_goes_to_hr_review_and_is_never_rejected(db):
    app = _parsed_application(db, 9)  # weak data analyst
    assert run_application_pipeline(db, app.id) == "hr_review"
    assert db.get(Application, app.id).status == "hr_review"
    note = db.scalars(select(StatusHistory).where(StatusHistory.application_id == app.id, StatusHistory.status == "hr_review")).one().note
    assert "below the shortlist threshold" in note


@pytest.mark.parametrize("flag", ["hidden_text", "possible_injection", "duplicate_cv"])
def test_suspicious_or_duplicate_cvs_are_never_shortlisted_automatically(db, flag):
    app = _parsed_application(db, 17, flags=[flag])  # a strong CV that would normally be shortlisted
    assert run_application_pipeline(db, app.id) == "hr_review"
    event = db.scalar(select(AuditLog).where(AuditLog.action == "application_screened"))
    assert flag in " ".join(event.details["reasons"])


def test_the_same_cv_uploaded_twice_is_sent_to_a_human(db):
    first, second = _parsed_application(db, 17, email="a@bulk.example.com"), _parsed_application(db, 17, email="b@bulk.example.com")
    assert "duplicate_cv" in db.get(CandidateProfile, second.id).flags
    assert run_application_pipeline(db, second.id) == "hr_review"


def test_no_core_cv_is_ever_rejected_by_the_pipeline(db):
    outcomes = {}
    for n in range(1, 73):
        app = _parsed_application(db, n)
        outcomes[n] = run_application_pipeline(db, app.id)
    assert set(outcomes.values()) <= {"shortlisted", "hr_review"}
    assert "shortlisted" in outcomes.values() and "hr_review" in outcomes.values()
    assert db.scalar(select(func.count()).select_from(StatusHistory).where(StatusHistory.status == "rejected")) == 0


def test_the_pipeline_only_accepts_parsed_applications_and_runs_once(db):
    fresh = Application(candidate_id=db.scalars(select(User.id)).first(), job_id="data_analyst", status="applied")
    db.add(fresh)
    db.commit()
    with pytest.raises(PipelineError, match="starts from 'parsed'"):
        run_application_pipeline(db, fresh.id)
    done = _parsed_application(db, 17)
    run_application_pipeline(db, done.id)
    with pytest.raises(PipelineError):
        run_application_pipeline(db, done.id)
    assert db.scalar(select(func.count()).select_from(Score).where(Score.application_id == done.id)) == 1
    with pytest.raises(PipelineError, match="not found"):
        run_application_pipeline(db, 999999)


def test_a_failure_saves_nothing(db, monkeypatch):
    app = _parsed_application(db, 17)

    def boom(cv, job):
        raise RuntimeError("scorer crashed")

    monkeypatch.setattr(graph_module, "score_candidate", boom)
    with pytest.raises(RuntimeError):
        run_application_pipeline(db, app.id)
    assert db.get(Application, app.id).status == "parsed"
    assert db.scalar(select(func.count()).select_from(Score)) == 0


def test_langgraph_and_the_plain_loop_give_the_same_decision(db):
    pytest.importorskip("langgraph")
    app = _parsed_application(db, 17)
    via_graph = graph_module._run_with_langgraph(db, app.id)
    db.rollback()
    via_loop = graph_module._run_sequential(db, app.id)
    db.rollback()
    assert via_graph["route"] == via_loop["route"] and via_graph["score"] == via_loop["score"]


def test_the_pipeline_still_works_without_langgraph(db, monkeypatch):
    monkeypatch.setattr(graph_module, "_langgraph_available", lambda: False)
    app = _parsed_application(db, 17)
    assert run_application_pipeline(db, app.id) == "shortlisted"


def test_langgraph_is_used_when_installed(db, monkeypatch):
    pytest.importorskip("langgraph")

    def fail(*a, **k):
        raise AssertionError("the plain loop must not run when LangGraph is installed")

    monkeypatch.setattr(graph_module, "_run_sequential", fail)
    assert run_application_pipeline(db, _parsed_application(db, 17).id) == "shortlisted"
