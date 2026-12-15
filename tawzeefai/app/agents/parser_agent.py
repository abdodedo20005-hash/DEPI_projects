"""Agent 1 of 6: the Parser Agent.

It is the only agent that reads the CV as a whole, and it only describes it. It never scores and never decides, so the
agents that follow can reason about a small structure instead of a wall of text.

Tools: read_masked_profile
Output: ParserOutput (app/agents/reports.py)
"""
from app.agents.base import Agent
from app.agents.prompts import PARSER_PROMPT
from app.agents.reports import ParserOutput

# years of experience -> seniority label, used only by the deterministic rule
SENIORITY_STEPS = ((8, "senior"), (3, "mid"), (0, "junior"))
SECTIONS = ("skills", "experience", "education", "projects")


class ParserAgent(Agent):
    name = "parser"
    role = "turns the masked CV into a validated structure (no scoring, no decisions)"
    schema = ParserOutput
    tools = ("read_masked_profile",)

    def evidence(self, state: dict) -> dict:
        return {"profile": self.call("read_masked_profile", state)}

    def system_prompt(self) -> str:
        return PARSER_PROMPT

    def user_prompt(self, state: dict, evidence: dict) -> str:
        return ("Masked CV profile (name, contact details, age, gender, marital/military status, place and university "
                f"are already removed):\n{evidence['profile']}\n\nDescribe this candidate as JSON.")

    def fallback(self, state: dict, evidence: dict) -> ParserOutput:
        """Read the structure straight out of the masked profile: no model, no guessing."""
        profile = evidence["profile"]
        skills = [skill for skill in profile["skills"] if skill]
        years = round(sum(float(role.get("years") or 0) for role in profile["experience"]), 1)
        missing = [section for section in SECTIONS if not profile[section]]
        summary = (f"{len(skills)} skills, {len(profile['experience'])} roles ({years} years), "
                   f"{len(profile['education'])} education entries, {len(profile['projects'])} projects")
        return ParserOutput(
            summary=summary,
            skills=skills,
            years_experience=min(years, 60),
            seniority=next(label for limit, label in SENIORITY_STEPS if years >= limit),
            profile_complete=not missing,
            missing_sections=missing,
            notes=["deterministic rule: read directly from the masked profile"],
        )
