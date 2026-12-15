"""The tools the agents may call.

An agent is (role + prompt + tools + one validated output). The tools are how an agent collects its evidence BEFORE it
reasons, so every claim it makes rests on something it actually read instead of on the model's imagination.

Two rules hold for every tool here:
  * a tool never writes to the database. The orchestrator owns every write, so no agent can change a status, a score
    or the audit trail on its own;
  * a tool never hands personal data to an agent that is not allowed to see it. `find_identity_leaks` returns field
    NAMES only, never the values, so the identity data cannot end up in a prompt or in the audit log.
"""
import re

from sqlalchemy.orm import Session

from app.contracts import MaskedCV, ScoreResult
from app.ingest.injection import detect_injection
from app.rag.index import chunk_count
from app.rag.retrieve import retrieve
from app.scoring.score import CONFIG

# Zero-width and bidirectional control characters: invisible to a human reading the PDF, visible to the parser.
INVISIBLE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u202a-\u202e\u2066-\u2069]")

# The identity fields of the original CV. Only their NAMES ever leave this module.
IDENTITY_FIELDS = ("name", "email", "phone", "governorate", "date_of_birth", "marital_status", "military_status",
                   "gender")

# The question the Policy agent asks the HR policy corpus. One fixed question, so the check is reproducible.
POLICY_QUESTION = ("Does our recruitment policy allow an automated screening step to move a candidate forward, and "
                   "what does it say about human review, discrimination and data protection in hiring?")


class Toolbox:
    """The toolbox the orchestrator hands to every agent: the database session and the rubric scorer live here."""

    def __init__(self, db: Session, scorer):
        self.db = db
        self.scorer = scorer

    # ---- Parser Agent ----------------------------------------------------------------------
    def read_masked_profile(self, state: dict) -> dict:
        """The masked CV: the only view of the candidate the screening side is allowed to use."""
        masked = state["masked"]
        return {
            "skills": masked.get("skills", []),
            "experience": masked.get("experience", []),
            "education": masked.get("education", []),
            "projects": masked.get("projects", []),
            "languages": masked.get("languages", []),
            "text_chars": len(masked.get("raw_text") or ""),
        }

    # ---- Screening Agent -------------------------------------------------------------------
    def read_profile_flags(self, state: dict) -> list[str]:
        """The flags the ingest layer already set (injection, hidden text, duplicate CV, incomplete CV...)."""
        return list(state.get("profile_flags") or [])

    def scan_text_for_hidden_instructions(self, state: dict) -> list[str]:
        """Run the deterministic injection detector and the invisible-character check over the CV text.

        Returns signal NAMES only ("prompt_injection_pattern", "invisible_characters"). The matched text is exactly
        what the attacker wrote, so it must not travel any further than this function.
        """
        text = state["masked"].get("raw_text") or ""
        signals = []
        if detect_injection(text):
            signals.append("prompt_injection_pattern")
        if INVISIBLE.search(text):
            signals.append("invisible_characters")
        return signals

    def is_duplicate_cv(self, state: dict) -> bool:
        """True when this exact file was uploaded for another application before."""
        return "duplicate_cv" in (state.get("profile_flags") or [])

    # ---- Ranking Agent ---------------------------------------------------------------------
    def read_rubric_score(self, state: dict) -> dict:
        """The score the deterministic rubric already computed. The LLM never invents this number."""
        score = state.get("score") or {}
        return {
            "total": score.get("total"),
            "breakdown": score.get("breakdown", {}),
            "flags": score.get("flags", []),
            "evidence": [(item.get("skill") or item.get("quote", ""))[:80] for item in score.get("evidence", [])],
        }

    def read_job_requirements(self, state: dict) -> dict:
        """What the job actually asks for, which is the only thing a ranking decision may rest on."""
        job = state.get("job") or {}
        return {
            "title": job.get("title", ""),
            "min_years": job.get("min_years", 0),
            "must_have": [spec.get("skill") for spec in job.get("must_have", [])],
            "nice_to_have": [spec.get("skill") for spec in job.get("nice_to_have", [])],
            "responsibilities": list(job.get("responsibilities", []))[:6],
        }

    def shortlist_threshold(self, state: dict) -> float:
        """The threshold from data/config/scoring_config.json, so the agent argues about the same number as the code."""
        return float(CONFIG["shortlist_threshold"])

    # ---- Bias Auditor Agent ----------------------------------------------------------------
    def list_identity_fields(self, state: dict) -> list[str]:
        """Which identity fields the ORIGINAL CV contains. Names only, never the values."""
        identity = state.get("identity") or {}
        return [key for key in IDENTITY_FIELDS if identity.get(key)]

    def find_identity_leaks(self, state: dict) -> list[str]:
        """Which identity values still appear in the masked text. Names only; this must be empty after masking."""
        identity = state.get("identity") or {}
        text = (state["masked"].get("raw_text") or "").lower()
        return [key for key in IDENTITY_FIELDS
                if identity.get(key) and len(str(identity[key])) >= 4 and str(identity[key]).lower() in text]

    # ---- Policy Agent ----------------------------------------------------------------------
    def search_policy(self, state: dict) -> list[dict]:
        """The HR policy passages about automated screening, human review and discrimination.

        Returns [] when the search index is empty (it is built at start-up, or with `python manage.py index`): the
        policy check then says it could not check, instead of pretending it did.
        """
        if chunk_count(self.db) == 0:
            return []
        hits = retrieve(self.db, POLICY_QUESTION, doc_types={"policy"}, k=3)
        return [{"doc": hit.chunk.doc_name, "section": hit.chunk.section, "page": hit.chunk.page,
                 "text": hit.chunk.content[:600]} for hit in hits]

    # ---- the one tool that is not a read: the deterministic rubric --------------------------
    def score_with_rubric(self, state: dict) -> ScoreResult:
        """Run the rubric from app/scoring/score.py. The orchestrator calls this once and stores the result."""
        return self.scorer(MaskedCV.model_validate(state["masked"]), state["job"])
