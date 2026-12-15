"""Agent 3 of 6: the Ranking Agent.

The score is not its job. The rubric in app/scoring/score.py computes the number deterministically, and the agent is
given that result: its job is to explain the fit and to recommend the next step. It can send a case to a human; it
cannot reject, and it cannot move a case past the threshold.

Tools: read_rubric_score, read_job_requirements, shortlist_threshold
Output: RankingOutput (app/agents/reports.py)
"""
from app.agents.base import Agent
from app.agents.prompts import RANKING_PROMPT
from app.agents.reports import RankingOutput


class RankingAgent(Agent):
    name = "ranking"
    role = "explains the rubric score against the job and recommends shortlist or a human review"
    schema = RankingOutput
    tools = ("read_rubric_score", "read_job_requirements", "shortlist_threshold")

    def evidence(self, state: dict) -> dict:
        return {
            "score": self.call("read_rubric_score", state),
            "job": self.call("read_job_requirements", state),
            "threshold": self.call("shortlist_threshold", state),
        }

    def system_prompt(self) -> str:
        return RANKING_PROMPT

    def user_prompt(self, state: dict, evidence: dict) -> str:
        return (f"Job: {evidence['job']}\n"
                f"Rubric result (computed in code, do not change it): {evidence['score']}\n"
                f"Shortlist threshold: {evidence['threshold']}\n\n"
                "Explain the fit and recommend the next step, as JSON.")

    def fallback(self, state: dict, evidence: dict) -> RankingOutput:
        """The rule the rubric already implies: at or above the threshold means shortlist, below means a human looks."""
        score, job, threshold = evidence["score"], evidence["job"], evidence["threshold"]
        total = float(score.get("total") or 0)
        must_have = [skill for skill in job["must_have"] if skill]
        missing = [flag.split(":", 1)[1] for flag in score.get("flags", []) if flag.startswith("missing_must_have:")]
        recommended = "shortlist" if total >= threshold and not missing else "hr_review"
        fit = "strong" if total >= threshold + 10 else "medium" if total >= threshold else "weak"
        reasons = [f"rubric total {total} against a shortlist threshold of {threshold}"]
        if missing:
            reasons.append("missing mandatory skills: " + ", ".join(missing))
        if not must_have:
            reasons.append("the job lists no mandatory skill, so the threshold decides")
        return RankingOutput(
            fit=fit,
            recommendation=recommended,
            strengths=[item for item in score.get("evidence", []) if item][:5],
            gaps=missing,
            reasons=reasons,
        )
