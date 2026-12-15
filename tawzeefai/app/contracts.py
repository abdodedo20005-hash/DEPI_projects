"""Module-to-module contracts. THE interface between teammates: change ONLY through a PR approved by the foundation owner.

Owners:  A = ingest (validate/parse/mask)   B = scoring   C = RAG   D = scheduling + orchestrator
Each function below DELEGATES to the owner's package (module path in the import line). The owner implements the
function THERE, keeps this exact signature, and satisfies the done-criteria in the docstring. Until then it raises NotImplementedError.
"""
from pydantic import BaseModel, Field


# ----------------------------------------------------------------------------- shared data shapes
class Experience(BaseModel):
    title: str
    company: str = ""
    start_year: int | None = None
    end_year: int | None = None  # None = present
    years: float | None = None
    bullets: list[str] = []


class Education(BaseModel):
    degree: str = ""
    field: str = ""
    institution: str = ""
    year: int | None = None


class ParsedCV(BaseModel):
    """Everything extracted from a CV, INCLUDING personal data. HR-only; never given to the scorer."""
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    governorate: str | None = None
    date_of_birth: str | None = None
    marital_status: str | None = None
    military_status: str | None = None
    gender: str | None = None
    skills: list[str] = []
    experience: list[Experience] = []
    education: list[Education] = []
    projects: list[str] = []
    languages: list[str] = []
    raw_text: str = ""
    flags: list[str] = []  # e.g. "possible_injection", "low_text_quality"


class MaskedCV(BaseModel):
    """What the scorer may see. No name, email, phone, gender, age/DOB, marital/military status, governorate,
    and no institution name (education keeps degree level + field only). `raw_text` is the masked text."""
    skills: list[str] = []
    experience: list[Experience] = []
    education: list[Education] = []
    projects: list[str] = []
    languages: list[str] = []
    raw_text: str = ""
    flags: list[str] = []


class EvidenceItem(BaseModel):
    criterion: str  # must_have | nice_to_have | experience | projects | education
    skill: str | None = None
    quote: str  # MUST be a substring of MaskedCV.raw_text (verified in code, never trusted from the LLM)
    in_evidence: bool = True  # False = skill only appears in the skills list (half credit)


class ScoreResult(BaseModel):
    total: float = Field(ge=0, le=100)
    breakdown: dict[str, float]  # keys: must_have, experience, nice_to_have, projects, education (points)
    evidence: list[EvidenceItem] = []
    flags: list[str] = []  # e.g. "missing_must_have:SQL"; hard filters flag, never delete
    config_version: int = 2


class Source(BaseModel):
    doc: str
    page: int | None = None
    section: str | None = None


class PolicyAnswer(BaseModel):
    answer: str
    sources: list[Source] = []
    found: bool  # False => the answer must tell the user to contact HR; never guess


class FileValidationError(Exception):
    """Raised by validate_file. `code` must be one of the keys in data/cvs/invalid/expected_errors.json values."""
    CODES = {"empty_file", "corrupt_pdf", "wrong_file_type", "unsupported_extension", "password_protected",
             "no_text_layer", "too_large"}

    def __init__(self, code: str, message: str):
        assert code in self.CODES, f"unknown error code {code}"
        self.code, self.message = code, message
        super().__init__(f"{code}: {message}")


# ----------------------------------------------------------------------------- function contracts
def validate_file(filename: str, content: bytes) -> str:
    """OWNER A (app/ingest/validate.py). Return the detected type 'pdf' | 'docx' or raise FileValidationError.
    Done when: every file in data/cvs/invalid/ raises the code listed in expected_errors.json, every file in
    data/cvs/files/ passes, and a 15 MB file raises too_large."""
    from app.ingest.validate import validate_file as _impl

    return _impl(filename, content)


def parse_cv(text: str) -> ParsedCV:
    """OWNER A (app/ingest/parse.py). Convert CV text into ParsedCV using app.llm (structured output).
    Done when: all 72 core CVs parse without exceptions and extracted skills/years/field match
    ground_truth in data/cvs/meta/*.json (report precision/recall); a malformed LLM answer retries once,
    then the application becomes 'parse_failed' (never a crash). Sets flags=['possible_injection'] for the 3 injection CVs."""
    from app.ingest.parse import parse_cv as _impl

    return _impl(text)


def mask_pii(cv: ParsedCV) -> MaskedCV:
    """OWNER A (app/ingest/mask.py). Remove identity data. Done when: for every CV, none of the planted_pii
    values (name, email, phone, governorate, dob, university) appears anywhere in the MaskedCV JSON."""
    from app.ingest.mask import mask_pii as _impl

    return _impl(cv)


def score_candidate(cv: MaskedCV, job: dict) -> ScoreResult:
    """OWNER B (app/scoring/score.py). Deterministic rubric from data/config/scoring_config.json (v2).
    The LLM may only EXTRACT; the arithmetic is code. Done when: same input -> same score 10 times, every
    evidence quote is a substring of cv.raw_text, ranking passes >= 8/10 test cases, and keyword-stuffed CVs
    rank below genuine ones."""
    from app.scoring.score import score_candidate as _impl

    return _impl(cv, job)


def answer_policy(question: str, job_id: str | None = None) -> PolicyAnswer:
    """OWNER C (app/rag/answer.py). Hybrid retrieval (metadata filter + vector + full-text + rerank), answer only from
    retrieved chunks, cite doc + page. Done when: evaluation/data/qa.json test split is measured and the 'not
    answerable' questions return found=False."""
    from app.rag.answer import answer_policy as _impl

    return _impl(question, job_id)
