"""The Orchestrator: the sixth agent. It dispatches the other five, collects their reports and owns the hard rules.

Five agents that each do what they like would be five programs, not a system. The orchestrator is the only component
that can move a candidate's status, and it only moves it through `app.status.can_transition`. It reads the agents'
reports, but a report can only ever ADD caution:

  * the Screening Agent runs before anything that reads the CV as a job application, and a halted case never reaches
    the Ranking, Bias or Policy agents at all, so an injected instruction reaches nobody;
  * the route is `shortlisted` only when the code rules AND every agent agree: one agent asking for a human is enough
    to send the case to `hr_review`;
  * `rejected` is not reachable from here. Only HR can reject, and only with a written reason.

Everything happens in the caller's transaction (see run_application_pipeline): either the whole step is stored or
nothing is.
"""
import logging
import re

from sqlalchemy.orm import Session

from app.agents.bias_agent import BiasAgent
from app.agents.parser_agent import ParserAgent
from app.agents.policy_agent import PolicyAgent
from app.agents.ranking_agent import RankingAgent
from app.agents.reports import AgentReport
from app.agents.screening_agent import ScreeningAgent
from app.agents.tools import IDENTITY_FIELDS, Toolbox
from app.audit import log_event
from app.models import Application, CandidateProfile, Job, Score, StatusHistory
from app.scoring.score import CONFIG
from app.status import can_transition

log = logging.getLogger("tawzeef.agents")

# a flag from the ingest layer that always means "a human must look at this", whatever an agent says
SUSPICIOUS_FLAGS = {"possible_injection", "hidden_text"}
REVIEW_FLAGS = SUSPICIOUS_FLAGS | {"duplicate_cv"}

AGENT_ORDER = ("parser", "screening", "ranking", "bias", "policy")


class PipelineError(ValueError):
    """The application cannot go through the pipeline (missing, wrong status, no masked profile...)."""


def identity_values(parsed: dict | None) -> dict:
    """The identity values of the original CV, kept in memory only, so the bias audit can look for leaks.

    They are never written to the database, the audit log or a prompt: the bias agent is told which fields exist, not
    what they say.
    """
    parsed = parsed or {}
    return {key: parsed.get(key) for key in IDENTITY_FIELDS if parsed.get(key)}


def scrub(value, identity: dict):
    """Belt and braces: remove any identity value from anything we are about to write to the audit log."""
    if isinstance(value, dict):
        return {key: scrub(item, identity) for key, item in value.items()}
    if isinstance(value, list):
        return [scrub(item, identity) for item in value]
    if isinstance(value, str):
        for raw in identity.values():
            if raw and len(str(raw)) >= 4:
                value = re.sub(re.escape(str(raw)), "[REDACTED]", value, flags=re.IGNORECASE)
    return value


def _move(db: Session, application: Application, new_status: str, note: str) -> None:
    """The only way a status changes: the state machine decides, then the history row is written."""
    ok, message = can_transition(application.status, new_status, "system")
    if not ok:
        raise PipelineError(message)
    application.status = new_status
    db.add(StatusHistory(application_id=application.id, status=new_status, actor_id=None, actor_role="system",
                         note=note))


def _headline(report: AgentReport) -> dict:
    """The one line of an agent report worth repeating in the summary event."""
    keys = ("verdict", "recommendation", "fit", "risk", "compliant", "checked")
    return {key: report.output[key] for key in keys if key in report.output}


class Orchestrator:
    """Holds the shared state, the agents, and the database writes for one pipeline run."""

    def __init__(self, db: Session, scorer):
        self.db = db
        self.toolbox = Toolbox(db, scorer)
        self.agents = {
            "parser": ParserAgent(self.toolbox),
            "screening": ScreeningAgent(self.toolbox),
            "ranking": RankingAgent(self.toolbox),
            "bias": BiasAgent(self.toolbox),
            "policy": PolicyAgent(self.toolbox),
        }

    # ---- node: load --------------------------------------------------------------------------
    def load(self, state: dict) -> dict:
        """Read the application, its masked profile and the job: the shared state every agent works from."""
        application = self.db.get(Application, state["application_id"])
        profile = self.db.get(CandidateProfile, state["application_id"])
        if application is None:
            raise PipelineError("application not found")
        if application.status != "parsed":
            raise PipelineError(f"the pipeline starts from 'parsed', not '{application.status}'")
        if profile is None or profile.masked_json is None:
            raise PipelineError("no masked profile: the CV must be parsed first")
        job = self.db.get(Job, application.job_id)
        if job is None:
            raise PipelineError("job not found")
        return {"masked": profile.masked_json, "job": job.spec, "profile_flags": list(profile.flags or []),
                "identity": identity_values(profile.parsed_json), "agents": {}, "reasons": []}

    # ---- node: parser ------------------------------------------------------------------------
    def run_parser(self, state: dict) -> dict:
        return self._with_report(state, "parser")

    # ---- node: screening ---------------------------------------------------------------------
    def run_screening(self, state: dict) -> dict:
        """Run the security gate, then apply the hard rule: a blocking signal halts the case here and now."""
        report = self.agents["screening"].run(state)
        agents = {**state.get("agents", {}), "screening": report}
        # the model may add a signal; it can never remove one. A flag the ingest layer set always counts.
        signals = sorted(set(report.output.get("signals") or []) | (REVIEW_FLAGS & set(state["profile_flags"])))
        if report.output.get("verdict") == "suspicious" or signals:
            if signals:
                reasons = ["needs a human look at the CV: " + ", ".join(signals)]
            else:
                reasons = ["the screening agent is not sure about this CV: "
                           + (report.output.get("explanation") or "no explanation given")]
            return {"agents": agents, "halt": {"signals": signals, "reasons": reasons},
                    "route": "hr_review", "reasons": reasons}
        return {"agents": agents}

    def should_halt(self, state: dict) -> bool:
        """True when the Screening Agent stopped the case before the reasoning agents."""
        return bool(state.get("halt"))

    # ---- node: screened (the status move that always happens) --------------------------------
    def mark_screened(self, state: dict) -> dict:
        application = self.db.get(Application, state["application_id"])
        if state.get("halt"):
            note = "screening agent halted the case before ranking: " + ", ".join(state["halt"]["signals"])
        else:
            note = "parser and screening agents finished: no blocking signal"
        _move(self.db, application, "screened", note)
        return {}

    # ---- node: ranking -----------------------------------------------------------------------
    def run_ranking(self, state: dict) -> dict:
        """Score with the rubric (code, deterministic), store the score, then let the agent explain it."""
        result = self.toolbox.score_with_rubric(state)
        self.db.add(Score(application_id=state["application_id"], total=result.total, breakdown=result.breakdown,
                          evidence=[item.model_dump(mode="json") for item in result.evidence], flags=result.flags,
                          config_version=result.config_version))
        scored = {**state, "score": result.model_dump(mode="json")}  # the agent reads the score it must explain
        return {"score": scored["score"], **self._with_report(scored, "ranking")}

    # ---- node: bias --------------------------------------------------------------------------
    def run_bias(self, state: dict) -> dict:
        return self._with_report(state, "bias")

    # ---- node: policy ------------------------------------------------------------------------
    def run_policy(self, state: dict) -> dict:
        return self._with_report(state, "policy")

    # ---- node: decide ------------------------------------------------------------------------
    def decide(self, state: dict) -> dict:
        """The route: `shortlisted` only when nothing at all objects, otherwise `hr_review`. Never `rejected`."""
        masked = state["masked"]
        reasons: list[str] = []
        threshold = CONFIG["shortlist_threshold"]
        total = state["score"]["total"]
        if not masked.get("skills") and not masked.get("experience"):
            reasons.append("the profile is empty (nothing could be read from the CV)")
        if total < threshold:
            reasons.append(f"score {total} is below the shortlist threshold {threshold}")
        ranking = state["agents"]["ranking"].output
        if ranking.get("recommendation") == "hr_review" and not reasons:
            reasons.append("the ranking agent recommends a human look: "
                           + "; ".join(ranking.get("reasons") or ["no reason given"]))
        bias = state["agents"]["bias"].output
        if bias.get("recommendation") == "human_review":
            reasons.append("the bias auditor asks for a human look: "
                           + "; ".join(bias.get("concerns") or ["no detail given"]))
        policy = state["agents"]["policy"].output
        if policy.get("checked") and not policy.get("compliant"):
            reasons.append("the policy agent found a policy problem: "
                           + "; ".join(policy.get("notes") or ["no detail given"]))
        return {"route": "hr_review" if reasons else "shortlisted", "reasons": reasons}

    # ---- node: finish ------------------------------------------------------------------------
    def finish(self, state: dict) -> dict:
        """Move the application to its route, and write the decision plus every agent report to the audit log."""
        application = self.db.get(Application, state["application_id"])
        target = state["route"]
        reasons = list(state.get("reasons") or [])
        score = state.get("score") or {}
        threshold = CONFIG["shortlist_threshold"]
        note = "; ".join(reasons) or f"score {score.get('total')} >= threshold {threshold}"
        _move(self.db, application, target, note)
        identity = state.get("identity") or {}
        agents = state.get("agents") or {}
        details = {"route": target, "total": score.get("total"), "threshold": threshold,
                   "config_version": score.get("config_version"), "reasons": reasons,
                   "flags": score.get("flags", []), "halted": bool(state.get("halt")),
                   "agents": {name: {"used_llm": report.used_llm, **_headline(report)}
                              for name, report in agents.items()}}
        log_event(self.db, action="application_screened", entity="application", entity_id=application.id,
                  actor_role="system", details=scrub(details, identity), commit=False)
        for name in AGENT_ORDER:
            report = agents.get(name)
            if report is not None:
                log_event(self.db, action="agent_report", entity="application", entity_id=application.id,
                          actor_role="system", details=scrub(report.audit_details(), identity), commit=False)
        return {}

    # ---- helper ------------------------------------------------------------------------------
    def _with_report(self, state: dict, name: str) -> dict:
        report = self.agents[name].run(state)
        return {"agents": {**state.get("agents", {}), name: report}}
