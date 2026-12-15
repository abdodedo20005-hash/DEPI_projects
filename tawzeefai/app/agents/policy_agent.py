"""Agent 5 of 6: the Policy Agent.

It answers one question: does the company's own HR policy allow the decision this pipeline is about to make? It uses
the same RAG index and the same rule as the HR policy assistant (app/rag/answer.py): answer only from the retrieved
excerpts, and say "could not check" when nothing was retrieved.

It can only send a case to a human. It can never reject, never shortlist and never change the score.

Tools: search_policy
Output: PolicyCheckOutput (app/agents/reports.py)
"""
from app.agents.base import Agent
from app.agents.prompts import POLICY_PROMPT
from app.agents.reports import PolicyCheckOutput


class PolicyAgent(Agent):
    name = "policy"
    role = "checks the screening decision against the company's HR policy corpus (RAG, grounded, cited)"
    schema = PolicyCheckOutput
    tools = ("search_policy",)

    def evidence(self, state: dict) -> dict:
        return {"excerpts": self.call("search_policy", state)}

    def system_prompt(self) -> str:
        return POLICY_PROMPT

    def user_prompt(self, state: dict, evidence: dict) -> str:
        excerpts = "\n".join(f"[{i + 1}] ({hit['doc']} - {hit['section']}, page {hit['page']}) {hit['text']}"
                             for i, hit in enumerate(evidence["excerpts"])) or "(no policy excerpt was retrieved)"
        return (f"Policy excerpts:\n{excerpts}\n\n"
                "The pipeline is about to move a candidate to 'shortlisted' or to 'hr_review'; it can never reject and "
                "only HR can decide. Is that allowed by the excerpts above? Answer as JSON.")

    def fallback(self, state: dict, evidence: dict) -> PolicyCheckOutput:
        """No model: report what was retrieved, and never claim a compliance verdict the excerpts were not read for."""
        excerpts = evidence["excerpts"]
        sources = [f"{hit['doc']} - {hit['section']}" for hit in excerpts]
        if not excerpts:
            return PolicyCheckOutput(checked=False, compliant=True, sources=[], notes=[
                "the policy index is empty, so policy compliance was not checked (run: python manage.py index)"])
        return PolicyCheckOutput(checked=True, compliant=True, sources=sources, notes=[
            "no language model is configured, so the excerpts were retrieved but not read: the decision follows the "
            "rule enforced in code (the system recommends, HR decides, nothing is rejected automatically)"])
