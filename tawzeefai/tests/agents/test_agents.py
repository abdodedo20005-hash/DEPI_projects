"""The six agents: each one has its own tools, prompt and validated output, and the orchestrator's halt paths.

These tests never use a real model: FakeLLM answers for the schema under test and falls back for the rest, so a test
can prove both halves of every agent (the model answer and the deterministic rule) without a key or a network call.
"""
import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

import app.agents.graph as graph_module
import app.llm as llm_module
from app.agents.graph import run_application_pipeline_traced
from app.agents.orchestrator import Orchestrator
from app.agents.reports import (BiasAuditOutput, ParserOutput, PolicyCheckOutput, RankingOutput, ScreeningOutput)
from app.contracts import score_candidate
from app.ingest.service import ingest_cv
from app.llm import FakeLLM
from app.models import Application, AuditLog, Score, User

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = {"parser": ParserOutput, "screening": ScreeningOutput, "ranking": RankingOutput,
           "bias": BiasAuditOutput, "policy": PolicyCheckOutput}


def _meta(n: int) -> dict:
    return json.loads((ROOT / f"data/cvs/meta/cv_{n:03d}.json").read_text(encoding="utf-8"))


def _parsed_application(db, n: int, email: str | None = None, flags: list[str] | None = None) -> Application:
    """A candidate + an application for CV n that went through validate -> parse -> mask (status 'parsed')."""
    meta = _meta(n)
    user = User(email=email or f"agent{n}@bulk.example.com", hashed_password="x", full_name="Candidate",
                role="candidate")
    db.add(user)
    db.flush()
    application = Application(candidate_id=user.id, job_id=meta["target_job"], status="applied")
    db.add(application)
    db.commit()
    profile = ingest_cv(db, application, user, meta["file"], (ROOT / "data/cvs/files" / meta["file"]).read_bytes())
    assert profile.parse_status == "parsed" and application.status == "parsed"
    if flags:
        profile.flags = sorted(set((profile.flags or []) + flags))
        db.commit()
    return application


def _with_model(answers: dict[str, object]) -> None:
    """Register canned model answers by schema name; every other agent falls back to its rule."""
    llm_module.set_llm(FakeLLM(answers))


def test_every_agent_returns_its_own_validated_output(db):
    """With no model at all, all five agents still answer, and every answer matches that agent's schema."""
    application = _parsed_application(db, 17)
    state = run_application_pipeline_traced(db, application.id)
    assert set(state["agents"]) == {"parser", "screening", "ranking", "bias", "policy"}
    for name, report in state["agents"].items():
        assert report.used_llm is False  # no key: the deterministic rule answered
        assert report.tools_used, f"{name} did not call any of its tools"
        SCHEMAS[name].model_validate(report.output)


def test_the_whole_pipeline_runs_on_model_answers(db):
    """All five agents answer from the model: nothing falls back, and the route is still the orchestrator's call."""
    application = _parsed_application(db, 17)
    _with_model({
        "ParserOutput": {"summary": "model summary", "skills": ["Python"], "years_experience": 5,
                         "seniority": "mid", "profile_complete": True, "missing_sections": [], "notes": []},
        "ScreeningOutput": {"verdict": "clean", "signals": [], "explanation": "no signal", "needs_human": False},
        "RankingOutput": {"fit": "strong", "recommendation": "shortlist", "strengths": ["Python"],
                          "gaps": [], "reasons": ["meets every must-have"]},
        "BiasAuditOutput": {"risk": "low", "attributes_considered": ["name"], "score_is_job_related": True,
                            "concerns": [], "recommendation": "proceed"},
        "PolicyCheckOutput": {"checked": True, "compliant": True, "notes": ["allowed"], "sources": ["policy - 2.4"]},
    })
    state = run_application_pipeline_traced(db, application.id)
    assert all(report.used_llm for report in state["agents"].values())
    assert state["route"] == "shortlisted" and state["score"]["total"] == 92.78


def test_the_parser_agent_uses_the_model_answer_when_one_is_registered(db):
    application = _parsed_application(db, 17)
    _with_model({"ParserOutput": {"summary": "model summary", "skills": ["Python"], "years_experience": 4,
                                  "seniority": "mid", "profile_complete": True, "missing_sections": [],
                                  "notes": []}})
    report = run_application_pipeline_traced(db, application.id)["agents"]["parser"]
    assert report.used_llm is True and report.output["summary"] == "model summary"


def test_a_broken_model_answer_falls_back_to_the_rule(db):
    """Invalid JSON must not break the pipeline: the agent retries once, then uses its own rule."""
    application = _parsed_application(db, 17)
    _with_model({"ParserOutput": "this is not JSON"})
    report = run_application_pipeline_traced(db, application.id)["agents"]["parser"]
    assert report.used_llm is False and report.error == "LLMError"
    assert report.output["skills"]  # the rule still read the CV


def test_a_model_that_says_clean_cannot_clear_a_flagged_cv(db):
    """The security rule is code, not a prompt: the model may add a signal, never remove one."""
    application = _parsed_application(db, 17, flags=["possible_injection"])
    _with_model({"ScreeningOutput": {"verdict": "clean", "signals": [], "explanation": "looks fine",
                                     "needs_human": False}})
    state = run_application_pipeline_traced(db, application.id)
    assert state["agents"]["screening"].output["verdict"] == "clean"  # the model did say clean
    assert state["route"] == "hr_review" and "possible_injection" in " ".join(state["reasons"])


@pytest.mark.parametrize("flag", ["possible_injection", "hidden_text", "duplicate_cv"])
def test_a_halted_cv_never_reaches_the_reasoning_agents(db, flag):
    """The case stops right after screening: the suspicious text is never read as a job application, and not scored."""
    application = _parsed_application(db, 17, flags=[flag])
    state = run_application_pipeline_traced(db, application.id)
    assert state["halt"]["signals"] == [flag]
    assert set(state["agents"]) == {"parser", "screening"}
    assert db.scalar(select(func.count()).select_from(Score).where(Score.application_id == application.id)) == 0
    assert db.get(Application, application.id).status == "hr_review"


def test_the_ranking_agent_can_send_a_strong_cv_to_a_human(db):
    application = _parsed_application(db, 17)  # would be shortlisted on the score alone
    _with_model({"RankingOutput": {"fit": "medium", "recommendation": "hr_review", "strengths": [],
                                   "gaps": ["deployment"], "reasons": ["the evidence is thin on deployment"]}})
    state = run_application_pipeline_traced(db, application.id)
    assert state["route"] == "hr_review"
    assert "the ranking agent recommends a human look" in " ".join(state["reasons"])


def test_the_ranking_agent_cannot_shortlist_a_weak_cv(db):
    application = _parsed_application(db, 9)  # score far below the threshold
    _with_model({"RankingOutput": {"fit": "strong", "recommendation": "shortlist", "strengths": ["great"],
                                   "gaps": [], "reasons": ["I like this candidate"]}})
    state = run_application_pipeline_traced(db, application.id)
    assert state["route"] == "hr_review" and "below the shortlist threshold" in " ".join(state["reasons"])


def test_the_bias_auditor_sends_a_leak_to_a_human(db):
    application = _parsed_application(db, 17)
    _with_model({"BiasAuditOutput": {"risk": "high", "attributes_considered": ["governorate"],
                                     "score_is_job_related": False,
                                     "concerns": ["identity data still readable in the masked profile: governorate"],
                                     "recommendation": "human_review"}})
    state = run_application_pipeline_traced(db, application.id)
    assert state["route"] == "hr_review"
    assert "the bias auditor asks for a human look" in " ".join(state["reasons"])


def test_the_bias_auditor_reports_field_names_never_values(db):
    """The whole audit trail, every event, is free of the identity values planted in the CV."""
    application = _parsed_application(db, 5)
    planted = _meta(5)["planted_pii"]
    run_application_pipeline_traced(db, application.id)
    dump = json.dumps([row.details for row in db.scalars(select(AuditLog)).all()])
    for key in ("name", "email", "phone", "governorate", "dob"):
        assert planted[key] not in dump
    reports = [row.details for row in db.scalars(select(AuditLog).where(AuditLog.action == "agent_report"))]
    bias = next(report for report in reports if report["agent"] == "bias")
    assert "governorate" in bias["output"]["attributes_considered"]  # the field name is what HR sees


def test_the_policy_agent_cannot_claim_a_verdict_it_did_not_check(db):
    """checked=false means nothing was retrieved, so a "not compliant" answer is not a reason to stop the case."""
    application = _parsed_application(db, 17)
    _with_model({"PolicyCheckOutput": {"checked": False, "compliant": False, "notes": ["no excerpt"],
                                       "sources": []}})
    assert run_application_pipeline_traced(db, application.id)["route"] == "shortlisted"


def test_the_policy_agent_sends_a_real_policy_problem_to_a_human(db):
    application = _parsed_application(db, 17)
    _with_model({"PolicyCheckOutput": {"checked": True, "compliant": False,
                                       "notes": ["the recruitment policy requires a named human reviewer"],
                                       "sources": ["01-employee-handbook.md - Recruitment"]}})
    state = run_application_pipeline_traced(db, application.id)
    assert state["route"] == "hr_review" and "the policy agent found a policy problem" in " ".join(state["reasons"])


def test_both_engines_record_the_same_agent_reports(db):
    """LangGraph and the plain loop are the same flow: same agents, same tools, same route."""
    application = _parsed_application(db, 17)
    via_graph = graph_module._run_with_langgraph(db, application.id)  # neither engine commits here
    db.rollback()
    via_loop = graph_module._run_sequential(db, application.id)
    db.rollback()
    assert via_graph["route"] == via_loop["route"]
    assert {name: report.output for name, report in via_graph["agents"].items()} == \
           {name: report.output for name, report in via_loop["agents"].items()}


def test_the_orchestrator_wires_exactly_five_agents(db):
    """A guard against an agent being added to the graph and forgotten in the orchestrator (or the other way round)."""
    orchestrator = Orchestrator(db, score_candidate)
    assert set(orchestrator.agents) == set(SCHEMAS)
    assert all(agent.tools for agent in orchestrator.agents.values())  # every agent has its own tools


def test_hr_can_read_the_agent_trace_and_a_candidate_cannot(client, login, db):
    """The same reports the audit log holds, in one place, for HR only."""
    from tests.ingest.conftest import cv_bytes, load_meta  # the shared CV helpers

    meta = load_meta(17)
    headers = login("candidate1")
    application_id = client.post("/applications", json={"job_id": meta["target_job"]}, headers=headers).json()["id"]
    client.post(f"/applications/{application_id}/cv", headers=headers,
                files={"file": (meta["file"], cv_bytes(meta), "application/pdf")})
    trace = client.get(f"/applications/{application_id}/agents", headers=login("hr"))
    assert trace.status_code == 200
    agents = {run["details"]["agent"] for run in trace.json()["runs"] if run["action"] == "agent_report"}
    assert agents == {"parser", "screening", "ranking", "bias", "policy"}
    assert client.get(f"/applications/{application_id}/agents", headers=headers).status_code == 403
