"""Agent 4 of 6: the Bias Auditor Agent.

The rubric is attribute-blind by construction: it only ever sees the masked CV, so a governorate, a university or a
marital status cannot move the score (evaluation/run_bias.py measures exactly that). This agent is the check that the
masking actually held for THIS candidate, and that the recommendation rests on job-relevant evidence only.

It reports field NAMES, never values: no name, place or university ever leaves this agent, so nothing can leak into a
prompt or into the audit log.

Tools: list_identity_fields, find_identity_leaks, read_rubric_score
Output: BiasAuditOutput (app/agents/reports.py)
"""
from app.agents.base import Agent
from app.agents.prompts import BIAS_PROMPT
from app.agents.reports import BiasAuditOutput


class BiasAgent(Agent):
    name = "bias"
    role = "checks that the masking held and that the recommendation is driven by job-relevant evidence"
    schema = BiasAuditOutput
    tools = ("list_identity_fields", "find_identity_leaks", "read_rubric_score")

    def evidence(self, state: dict) -> dict:
        return {
            "identity_fields": self.call("list_identity_fields", state),
            "leaks": self.call("find_identity_leaks", state),
            "score": self.call("read_rubric_score", state),
        }

    def system_prompt(self) -> str:
        return BIAS_PROMPT

    def user_prompt(self, state: dict, evidence: dict) -> str:
        return (f"Identity fields present in the original CV (names only): {evidence['identity_fields']}\n"
                f"Identity values still visible in the masked text (names only): {evidence['leaks']}\n"
                f"Rubric breakdown the score was built from: {evidence['score'].get('breakdown')}\n"
                f"Evidence the rubric found: {evidence['score'].get('evidence')}\n\n"
                "Audit this decision for bias, as JSON.")

    def fallback(self, state: dict, evidence: dict) -> BiasAuditOutput:
        """A leak in the masked text is a real bug, so it is the only thing that stops the case. Everything else is
        reported and the case proceeds: the rubric already cannot read the identity data."""
        leaks = evidence["leaks"]
        if leaks:
            return BiasAuditOutput(
                risk="high",
                attributes_considered=evidence["identity_fields"],
                score_is_job_related=True,
                concerns=["identity data still readable in the masked profile: " + ", ".join(leaks)],
                recommendation="human_review",
            )
        concerns = []
        if not evidence["score"].get("evidence"):
            concerns.append("the rubric found no quotable evidence in the CV, so the score rests on listed skills only")
        return BiasAuditOutput(
            risk="medium" if concerns else "low",
            attributes_considered=evidence["identity_fields"],
            score_is_job_related=True,
            concerns=concerns,
            recommendation="proceed",
        )
