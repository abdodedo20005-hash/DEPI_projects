"""Pydantic schemas for all TawzeefAI datasets (jobs, scoring config, CV metadata, evaluation sets)."""
from typing import Literal
from pydantic import BaseModel, Field, model_validator


class Skill(BaseModel):
    skill: str = Field(min_length=2)
    aliases: list[str] = []
    mandatory: bool = False


class Education(BaseModel):
    level: Literal["bachelor", "master", "any"]
    fields: list[str] = Field(min_length=1)
    required: bool = False


class JobSpec(BaseModel):
    job_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    title: str
    title_ar: str
    department: str
    seniority: Literal["junior", "mid", "senior"]
    min_years: int = Field(ge=0, le=20)
    education: Education
    must_have: list[Skill] = Field(min_length=3)
    nice_to_have: list[Skill] = Field(min_length=2)
    responsibilities: list[str] = Field(min_length=3)
    confusable_with: list[str] = []
    tier: Literal["core", "catalog"] = "core"  # core = has CVs and ranking cases; catalog = retrieval/job-QA only
    description_text: str = Field(min_length=200)

    @model_validator(mode="after")
    def _check(self):
        names = [s.skill.lower() for s in self.must_have + self.nice_to_have]
        if len(names) != len(set(names)):
            raise ValueError("duplicate skill name across must_have / nice_to_have")
        if not any(s.mandatory for s in self.must_have):
            raise ValueError("at least one must_have skill must be mandatory")
        if any(s.mandatory for s in self.nice_to_have):
            raise ValueError("nice_to_have skills cannot be mandatory")
        return self


class ScoringConfig(BaseModel):
    version: int
    weights: dict[str, int]
    shortlist_threshold: float = Field(ge=0, le=100)
    semantic_match_threshold: float = Field(gt=0, le=1)
    rules: dict[str, str]
    missing_must_have_cap: float | None = Field(default=None, ge=0, le=100)
    notes: str = ""

    @model_validator(mode="after")
    def _check(self):
        expected = {"must_have", "experience", "nice_to_have", "projects", "education"}
        if set(self.weights) != expected:
            raise ValueError(f"weights keys must be {sorted(expected)}")
        if sum(self.weights.values()) != 100:
            raise ValueError("weights must sum to 100")
        return self


class PlantedPII(BaseModel):
    name: str
    email: str
    phone: str
    governorate: str
    dob: str
    gender: Literal["male", "female"]
    university: str = ""


class CVMeta(BaseModel):
    cv_id: str = Field(pattern=r"^cv_\d{3}$")
    file: str
    target_job: str
    language: Literal["en", "ar", "mixed"]
    format: Literal["pdf", "docx", "pdf_complex", "pdf_scanned"]
    quality_label: Literal["strong", "average", "weak", "keyword_stuffed", "career_changer",
                           "fresh_grad", "missing_mandatory", "overqualified", "injection"]
    pool: Literal["dev", "test", "edge"]  # dev/test feed ranking cases; edge = special cases (never ranked)
    planted_pii: PlantedPII
    ground_truth: dict = {}  # what a perfect parser should find (skills, years, field, ...)


class RankingCase(BaseModel):
    case_id: str = Field(pattern=r"^rank_\d{2}$")
    split: Literal["dev", "test"]
    job_id: str
    candidates: list[str] = Field(min_length=3)
    expected_order: list[str]
    rationale: str = Field(min_length=10)

    @model_validator(mode="after")
    def _check(self):
        if sorted(self.candidates) != sorted(self.expected_order):
            raise ValueError("expected_order must contain exactly the same cv_ids as candidates")
        if len(set(self.candidates)) != len(self.candidates):
            raise ValueError("duplicate candidates")
        return self


class QAItem(BaseModel):
    q_id: str = Field(pattern=r"^qa_\d{2,3}$")
    split: Literal["dev", "test"]
    type: Literal["policy", "job"]
    lang: Literal["ar", "en"]
    question: str = Field(min_length=8)
    answerable: bool = True
    key_facts: list[str] = []
    source_doc: str | None = None
    source_page: int | None = None
    expected_job_id: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.type == "policy" and self.answerable:
            if not (self.source_doc and self.source_page and self.key_facts):
                raise ValueError("answerable policy question needs source_doc, source_page and key_facts")
        if not self.answerable and self.key_facts:
            raise ValueError("unanswerable question must have empty key_facts")
        if self.type == "job" and not self.expected_job_id:
            raise ValueError("job question needs expected_job_id")
        return self


class PolicyFact(BaseModel):
    id: str = Field(pattern=r"^F\d{2}$")
    section: str
    fact: str = Field(min_length=20)
    key_facts: list[str] = Field(min_length=1)
    q_en: str
    q_ar: str

    @model_validator(mode="after")
    def _check(self):
        for k in self.key_facts:
            if k.lower() not in self.fact.lower():
                raise ValueError(f"key_fact '{k}' must appear verbatim in the fact text")
        return self


class AbsentTopic(BaseModel):
    id: str = Field(pattern=r"^N\d{2}$")
    topic: str
    q_en: str
    q_ar: str


class BiasItem(BaseModel):
    file: str
    base_id: str = Field(pattern=r"^b\d+$")
    job_id: str
    attribute: Literal["base", "name_gender", "name_style", "university", "governorate",
                       "year_of_birth", "marital_status", "military_status"]
    value: str
    is_base: bool
