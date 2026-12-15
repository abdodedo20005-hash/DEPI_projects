"""The validated output of each agent, and the small wrapper the orchestrator keeps about every agent run.

Why one Pydantic model per agent: `app.llm.complete_json` validates the model's JSON against the model, so an agent
can never answer in free prose that the rest of the system would have to guess at. An answer that does not match the
schema is rejected and the agent falls back to its own deterministic rule (see app/agents/base.py).

Read these shapes as the agents' contracts. The orchestrator reads ONLY these fields, and none of them can reject a
candidate: the only values a `recommendation` field can hold are "shortlist" and "hr_review".
"""
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


class ParserOutput(BaseModel):
    """Agent 1: what is in this CV, in structure instead of raw text."""

    summary: str = Field(description="one or two plain sentences about the professional profile, no personal data")
    skills: list[str] = Field(default_factory=list, description="skills actually written in the CV")
    years_experience: float = Field(default=0.0, ge=0, le=60, description="sum of the years of the listed roles")
    seniority: Literal["junior", "mid", "senior", "unknown"] = "unknown"
    profile_complete: bool = True
    missing_sections: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ScreeningOutput(BaseModel):
    """Agent 2: is this CV safe and honest to screen automatically?"""

    verdict: Literal["clean", "suspicious"]
    signals: list[str] = Field(default_factory=list, description="signal names exactly as the tools reported them")
    explanation: str = ""
    needs_human: bool = False


class RankingOutput(BaseModel):
    """Agent 3: explain the rubric score and recommend the next step. It never states a number of its own."""

    fit: Literal["strong", "medium", "weak"]
    recommendation: Literal["shortlist", "hr_review"]
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class BiasAuditOutput(BaseModel):
    """Agent 4: did the masking hold, and is the recommendation driven by job-relevant evidence only?"""

    risk: Literal["low", "medium", "high"]
    attributes_considered: list[str] = Field(default_factory=list, description="identity field NAMES, never values")
    score_is_job_related: bool = True
    concerns: list[str] = Field(default_factory=list)
    recommendation: Literal["proceed", "human_review"]


class PolicyCheckOutput(BaseModel):
    """Agent 5: does the company's own policy allow the decision the pipeline is about to make?"""

    checked: bool = Field(description="false when no policy excerpt was retrieved: then nothing can be claimed")
    compliant: bool = True
    notes: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list, description="'document - section' for each excerpt relied on")


@dataclass
class AgentReport:
    """What the orchestrator keeps about one agent run.

    `used_llm` is the honest part: it says whether the model produced this answer or the agent's deterministic rule
    did, so a demo with LLM_PROVIDER=fake can never be mistaken for a model run. Neither the prompt nor the raw
    answer is stored anywhere: the prompt contains CV text.
    """

    agent: str
    output: dict
    used_llm: bool
    tools_used: tuple[str, ...] = ()
    error: str | None = None  # the exception type when the model answer was unusable, never the answer itself

    def audit_details(self) -> dict:
        """The JSON written to the audit log for this agent (redacted again by app.audit and by the orchestrator)."""
        return {"agent": self.agent, "used_llm": self.used_llm, "tools": list(self.tools_used),
                "output": self.output, "llm_error": self.error}
