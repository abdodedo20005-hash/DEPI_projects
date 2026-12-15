"""The Agent base class: name, role, own tools, own prompt, ONE validated output.

Every agent runs the same four steps, which is what makes them agents instead of five ad-hoc functions:

    tools    -> collect the evidence (no LLM involved, and no writes)
    prompt   -> the role, its rules, and the evidence it just collected
    LLM      -> app.llm.complete_json(system, user, schema): exactly one validated JSON object
    fallback -> if no key is configured, the provider is rate-limited, or the answer does not match the schema, the
                agent's own deterministic rule produces the same shape

That last step is the reason the pipeline still runs with LLM_PROVIDER=fake and with no key at all: the agents degrade
to rules, the route does not change, and the report says honestly which one produced the answer (`used_llm`).
"""
import logging
from typing import Any

from pydantic import BaseModel

from app.agents.reports import AgentReport
from app.llm import LLMClient, LLMError, get_llm

log = logging.getLogger("tawzeef.agents")


class Agent:
    """One agent. Subclasses set the class attributes and implement the three methods below."""

    name = "agent"
    role = ""
    schema: type[BaseModel]  # the validated output of this agent
    tools: tuple[str, ...] = ()  # the tools this agent is allowed to call
    max_tokens = 900

    def __init__(self, toolbox, llm: LLMClient | None = None):
        self.toolbox = toolbox
        self._llm = llm  # a fixed client (tests inject a FakeLLM here); None = the shared app.llm client
        self._used: list[str] = []

    # ---- tools ------------------------------------------------------------------------------
    def call(self, tool: str, state: dict) -> Any:
        """Call one of this agent's declared tools. An agent cannot call a tool it does not declare."""
        if tool not in self.tools:
            raise AttributeError(f"agent {self.name} has no tool {tool}")
        self._used.append(tool)
        return getattr(self.toolbox, tool)(state)

    def evidence(self, state: dict) -> dict:
        """Everything this agent reads before it reasons. Subclasses override it."""
        return {}

    # ---- prompt -----------------------------------------------------------------------------
    def system_prompt(self) -> str:
        raise NotImplementedError

    def user_prompt(self, state: dict, evidence: dict) -> str:
        raise NotImplementedError

    # ---- the deterministic rule used when the LLM is not available ---------------------------
    def fallback(self, state: dict, evidence: dict) -> BaseModel:
        raise NotImplementedError

    # ---- run --------------------------------------------------------------------------------
    def run(self, state: dict) -> AgentReport:
        """Collect the evidence, ask the model, and fall back to the rule when the model cannot answer."""
        self._used = []
        evidence = self.evidence(state)
        try:
            answer = (self._llm or get_llm()).complete_json(
                self.system_prompt(), self.user_prompt(state, evidence), self.schema, max_tokens=self.max_tokens
            )
            used_llm, error = True, None
        except (LLMError, ValueError) as exc:  # LLMError: no key / rate limit / invalid JSON after the retry
            answer = self.fallback(state, evidence)
            used_llm, error = False, type(exc).__name__
            log.debug("agent %s used its deterministic rule (%s)", self.name, error)
        log.info("agent=%s used_llm=%s tools=%s", self.name, used_llm, ",".join(self._used))
        return AgentReport(agent=self.name, output=answer.model_dump(mode="json"), used_llm=used_llm,
                           tools_used=tuple(self._used), error=error)
