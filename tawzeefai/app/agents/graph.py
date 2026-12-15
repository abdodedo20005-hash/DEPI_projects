"""The screening graph: a parsed application goes through six agents and ends `shortlisted` or `hr_review`.

The agents themselves live in app/agents/*_agent.py and are coordinated by app/agents/orchestrator.py. This module only
wires them into a graph and owns the two entry points, so the whole thing reads as one flow:

    load -> parser -> screening -> screened -+-> ranking -> bias -> policy -> decide -+-> shortlist
                                             |                                       +-> hr_review
                                             +-> hr_review   (a suspicious CV stops here)

Hard rules (enforced in app/agents/orchestrator.py, checked by tests):
  * the orchestrator NEVER rejects: the only terminal statuses it can reach are `shortlisted` and `hr_review`;
  * every transition goes through app.status.can_transition and is written to status_history and to the audit log;
  * a suspicious CV (hidden text / prompt injection) or a duplicate CV is never shortlisted automatically, and never
    reaches the agents that would read it as a job application;
  * everything is stored in one database transaction: either the whole step happens or nothing does.

LangGraph builds the graph when it is installed; otherwise the same node functions run in a plain loop (same result).
Memory across sessions = the database: applications, status_history, scores (a candidate can come back and see where
they stand).
"""
import logging
from typing import Callable, Literal, TypedDict

from sqlalchemy.orm import Session

from app.agents.orchestrator import (  # noqa: F401  (REVIEW_FLAGS/SUSPICIOUS_FLAGS are re-exported on purpose)
    REVIEW_FLAGS,
    SUSPICIOUS_FLAGS,
    Orchestrator,
    PipelineError,
)
from app.agents.reports import AgentReport
from app.contracts import MaskedCV, score_candidate

log = logging.getLogger("tawzeef.agents")

# the nodes, in the order the plain loop runs them
NODE_ORDER = ("load", "parser", "screening", "screened", "ranking", "bias", "policy", "decide")


class PipelineState(TypedDict, total=False):
    application_id: int
    masked: dict
    job: dict
    profile_flags: list[str]
    identity: dict  # identity values of the original CV: in memory only, never stored
    agents: dict[str, AgentReport]
    score: dict
    route: Literal["shortlisted", "hr_review"]
    reasons: list[str]
    halt: dict


def _scorer(cv: MaskedCV, job: dict):
    """Indirection so tests and the evaluation scripts can swap the rubric scorer (monkeypatched as score_candidate)."""
    return score_candidate(cv, job)


def _langgraph_available() -> bool:
    try:
        import langgraph.graph  # noqa: F401
        return True
    except ImportError:
        return False


def _make_nodes(db: Session) -> dict[str, Callable[[PipelineState], dict]]:
    """One orchestrator per run, closing over the database session; each node takes the state and returns its changes."""
    orchestrator = Orchestrator(db, _scorer)
    return {
        "load": orchestrator.load,
        "parser": orchestrator.run_parser,
        "screening": orchestrator.run_screening,
        "screened": orchestrator.mark_screened,
        "ranking": orchestrator.run_ranking,
        "bias": orchestrator.run_bias,
        "policy": orchestrator.run_policy,
        "decide": orchestrator.decide,
        # both terminal nodes are the same function: it reads the route from the state
        "shortlist": orchestrator.finish,
        "hr_review": orchestrator.finish,
    }


def _run_with_langgraph(db: Session, application_id: int) -> PipelineState:
    from langgraph.graph import END, START, StateGraph

    nodes = _make_nodes(db)
    graph = StateGraph(PipelineState)
    for name in (*NODE_ORDER, "shortlist", "hr_review"):
        graph.add_node(name, nodes[name])
    graph.add_edge(START, "load")
    graph.add_edge("load", "parser")
    graph.add_edge("parser", "screening")
    graph.add_edge("screening", "screened")
    # a halted case skips ranking, bias and policy: the suspicious text never reaches an agent that judges the CV
    graph.add_conditional_edges("screened", lambda state: "hr_review" if state.get("halt") else "ranking",
                                {"ranking": "ranking", "hr_review": "hr_review"})
    graph.add_edge("ranking", "bias")
    graph.add_edge("bias", "policy")
    graph.add_edge("policy", "decide")
    graph.add_conditional_edges("decide", lambda state: "shortlist" if state["route"] == "shortlisted" else "hr_review",
                                {"shortlist": "shortlist", "hr_review": "hr_review"})
    graph.add_edge("shortlist", END)
    graph.add_edge("hr_review", END)
    return graph.compile().invoke({"application_id": application_id})


def _run_sequential(db: Session, application_id: int) -> PipelineState:
    """The same flow without LangGraph: same nodes, same branches, same result."""
    nodes = _make_nodes(db)
    state: PipelineState = {"application_id": application_id}
    for name in NODE_ORDER[:4]:  # load, parser, screening, screened
        state.update(nodes[name](state))
    if state.get("halt"):
        state.update(nodes["hr_review"](state))
        return state
    for name in NODE_ORDER[4:]:  # ranking, bias, policy, decide
        state.update(nodes[name](state))
    state.update(nodes["shortlist" if state["route"] == "shortlisted" else "hr_review"](state))
    return state


def _run(db: Session, application_id: int, engine: str | None) -> PipelineState:
    use_graph = (engine or ("langgraph" if _langgraph_available() else "sequential")) == "langgraph"
    try:
        state = (_run_with_langgraph if use_graph else _run_sequential)(db, application_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return state


def run_application_pipeline(db: Session, application_id: int, engine: str | None = None) -> str:
    """Run the six-agent pipeline for one PARSED application and return its new status ('shortlisted' or 'hr_review').

    engine: 'langgraph' | 'sequential' | None (None = LangGraph when installed). Raises PipelineError when the
    application cannot be processed; nothing is saved in that case.
    """
    return _run(db, application_id, engine)["route"]


def run_application_pipeline_traced(db: Session, application_id: int, engine: str | None = None) -> PipelineState:
    """Same pipeline, same transaction, but returns the whole state: every agent's report and the reasons.

    Used by `python manage.py agents` to show what each agent decided, and by tests that check an individual agent.
    """
    return _run(db, application_id, engine)
