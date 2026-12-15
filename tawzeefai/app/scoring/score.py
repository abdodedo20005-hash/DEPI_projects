"""Deterministic, evidence-aware candidate scoring."""
import json
import re
from pathlib import Path

from app.contracts import EvidenceItem, MaskedCV, ScoreResult

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((ROOT / "data/config/scoring_config.json").read_text(encoding="utf-8"))
# credit for a skill that is only listed (never demonstrated) and the penalty for a missing mandatory skill: both are
# tuned on the dev split and read from the config so a change is a documented number, not a hidden constant
LISTED_CREDIT = CONFIG.get("listed_credit", 0.5)
MISSING_PENALTY = CONFIG.get("missing_mandatory_penalty", 15.0)
# A CV missing a mandatory skill can never reach the shortlist, but it keeps a ranking position among the
# candidates who are also missing one. Absent from the config, no ceiling is applied.
MISSING_CAP = CONFIG.get("missing_must_have_cap")
SEMANTIC_MATCHING = CONFIG.get("semantic_matching", False)
SEMANTIC_THRESHOLD = CONFIG.get("semantic_match_threshold", 0.75)
# Optional second weight set for roles that ask for little or no experience: a fresh graduate has no years to show, so
# demonstrated project work carries more of the score there. Absent from the config, every job uses `weights`.
WEIGHTS_FRESH = CONFIG.get("weights_fresh")
FRESH_MAX_YEARS = CONFIG.get("fresh_max_years", 1)
# credit for a skill demonstrated in a project rather than in a job, and whether a role's title counts as relevant
# experience when it shares a word with the posting's role. Both default to today's behaviour.
PROJECT_CREDIT = CONFIG.get("project_credit", 1.0)
TITLE_WORD_MATCHING = CONFIG.get("title_word_matching", False)
TITLE_STOPWORDS = {"senior", "junior", "mid", "level", "lead", "principal"}


def weights_for(job: dict) -> dict:
    """The weight set this job is scored with. Config-driven, so a change is a documented number, not a hidden branch."""
    if WEIGHTS_FRESH and job.get("min_years", 0) <= FRESH_MAX_YEARS:
        return WEIGHTS_FRESH
    return CONFIG["weights"]


def _contains(text: str, term: str) -> bool:
    r"""Whole-word match with ASCII-only boundaries.

    `\w` includes Arabic letters, so a skill written straight after an Arabic word ("باستخدامPython") used to
    match nothing and an Arabic CV lost credit for skills it clearly demonstrated. The parser already uses
    ASCII-only boundaries for the same reason (see app/ingest/fake_parser.py::_skills).
    """
    return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])", text, re.IGNORECASE))


def _skill_names(spec: dict) -> list[str]:
    return [spec["skill"], *spec.get("aliases", [])]


def _evidence_text(cv: MaskedCV) -> list[str]:
    texts = list(cv.projects)
    for experience in cv.experience:
        texts.extend(experience.bullets)
    return [text for text in texts if text]


def _semantic_quote(cv: MaskedCV, names: list[str]) -> tuple[str | None, bool]:
    """A CV line that means the skill without naming it ("built recommendation models" for machine learning).

    Off unless `semantic_matching` is true in scoring_config.json: it is measured on the dev split before it is turned on,
    and with FAKE_EMBEDDINGS the vectors are a hashed bag of words, so the gain there is limited to shared words.
    """
    if not SEMANTIC_MATCHING:
        return None, False
    from app.embeddings import cosine, embed

    evidence = _evidence_text(cv)
    lines = evidence + [skill for skill in cv.skills if skill]
    if not lines:
        return None, False
    vectors = embed([*names, *lines])
    name_vectors, line_vectors = vectors[:len(names)], vectors[len(names):]
    best_score, best_index = 0.0, -1
    for index, line_vector in enumerate(line_vectors):
        for name_vector in name_vectors:
            score = cosine(name_vector, line_vector)
            if score > best_score:
                best_score, best_index = score, index
    if best_index < 0 or best_score < SEMANTIC_THRESHOLD:
        return None, False
    line = lines[best_index]
    in_evidence = best_index < len(evidence)
    if line not in cv.raw_text:
        return None, False
    return line, in_evidence


def _experience_text(cv: MaskedCV) -> list[str]:
    return [bullet for experience in cv.experience for bullet in (experience.bullets or []) if bullet]


def _in_raw(text: str, raw: str) -> bool:
    """True when a parsed line appears in the CV text, allowing for the line wrapping of the PDF."""
    if not text:
        return False
    if text in raw:
        return True
    return re.sub(r"\s+", " ", text).strip() in re.sub(r"\s+", " ", raw)


def _skill_credit(cv: MaskedCV, spec: dict) -> tuple[float, str | None, bool]:
    names = _skill_names(spec)
    # work evidence first: a skill used in a job outranks the same skill used in a course project
    for text in _experience_text(cv):
        if any(_contains(text, name) for name in names) and _in_raw(text, cv.raw_text):
            return 1.0, text, True
    for text in cv.projects:
        if any(_contains(text, name) for name in names) and _in_raw(text, cv.raw_text):
            return PROJECT_CREDIT, text, True
    listed = any(_contains(" ".join(cv.skills), name) for name in names)
    if listed:
        for skill in cv.skills:
            if any(_contains(skill, name) for name in names) and _in_raw(skill, cv.raw_text):
                return LISTED_CREDIT, skill, False
        for name in names:  # the skill is listed but not copied verbatim: quote the matching words found in the CV text
            m = re.search(re.escape(name), cv.raw_text, re.IGNORECASE)
            if m:
                return LISTED_CREDIT, m.group(0), False
        return LISTED_CREDIT, None, False  # honest: credit without a quote rather than a meaningless one-character "evidence"
    quote, in_evidence = _semantic_quote(cv, names)
    if quote:
        return LISTED_CREDIT, quote, in_evidence
    return 0.0, None, False


def _skill_score(cv: MaskedCV, specs: list[dict], criterion: str) -> tuple[float, list[EvidenceItem], list[str]]:
    if not specs:
        return 0.0, [], []
    credits, evidence, flags = [], [], []
    for spec in specs:
        credit, quote, in_evidence = _skill_credit(cv, spec)
        credits.append(credit)
        if criterion == "must_have" and spec.get("mandatory") and credit == 0:
            flags.append(f"missing_must_have:{spec['skill']}")
        if quote:
            evidence.append(EvidenceItem(criterion=criterion, skill=spec["skill"], quote=quote,
                                         in_evidence=in_evidence))
    return sum(credits) / len(credits), evidence, flags


def _role_terms(job: dict) -> list[str]:
    """Words that make a role relevant to this posting: the role template ("backend_developer") and the title, minus
    generic seniority words that appear on almost every CV."""
    words = []
    for source in (str(job.get("role") or job.get("role_template") or job.get("job_id") or ""), job.get("title", "")):
        for word in re.split(r"[^A-Za-z]+", source):
            if len(word) >= 4 and word.lower() not in TITLE_STOPWORDS:
                words.append(word)
    return words


def _experience_score(cv: MaskedCV, job: dict) -> tuple[float, list[EvidenceItem]]:
    terms = [name for spec in job.get("must_have", []) + job.get("nice_to_have", []) for name in _skill_names(spec)]
    terms.append(job.get("title", ""))
    if TITLE_WORD_MATCHING:
        terms.extend(_role_terms(job))
    terms.extend(job.get("responsibilities", []))
    relevant_years = 0
    evidence = []
    for exp in cv.experience:
        text = " ".join([exp.title or "", *(exp.bullets or [])])
        if any(_contains(text, term) for term in terms if len(term) >= 3):
            relevant_years += exp.years or 0
            if exp.title and exp.title in cv.raw_text:
                evidence.append(EvidenceItem(criterion="experience", quote=exp.title))
    min_years = job.get("min_years", 0)
    score = 1.0 if not min_years else min(1.0, relevant_years / min_years)
    return score, evidence


def _projects_score(cv: MaskedCV, job: dict) -> tuple[float, list[EvidenceItem]]:
    terms = [name for spec in job.get("must_have", []) + job.get("nice_to_have", []) for name in _skill_names(spec)]
    projects = list(cv.projects)
    if not projects:
        # the fallback reads raw lines, so it must not pick up an experience bullet: that line already earned credit
        # under the experience criterion, and counting it twice inflates a CV that has no Projects section at all
        experience_lines = {bullet.strip() for exp in cv.experience for bullet in (exp.bullets or [])}
        projects = [line.strip("•- ").strip() for line in cv.raw_text.splitlines()
                    if line.strip("•- ").strip() not in experience_lines
                    and ("project" in line.lower() or ("•" in line and any(_contains(line, term) for term in terms)))]
    relevant = sum(1 for project in projects if any(_contains(project, term) for term in terms))
    evidence = [EvidenceItem(criterion="projects", quote=project)
                for project in projects if project in cv.raw_text
                and any(_contains(project, term) for term in terms)]
    score = 0.0 if relevant == 0 else 0.5 if relevant == 1 else 1.0
    return score, evidence


def _education_score(cv: MaskedCV, job: dict) -> tuple[float, list[EvidenceItem]]:
    fields = job.get("education", {}).get("fields", [])
    level_score = 0.0
    field_score = 0.0
    evidence = []
    level_terms = ("bachelor", "bsc", "b.sc", "bs", "ba", "licence")
    for edu in cv.education:
        degree = (edu.degree or "").lower()
        field = edu.field or ""
        if any(term in degree for term in level_terms):
            level_score = 0.5
        if any(_contains(field, allowed) for allowed in fields):
            field_score = 0.5
            if field and field in cv.raw_text:
                evidence.append(EvidenceItem(criterion="education", quote=field))
    return level_score + field_score, evidence


def score_candidate(cv: MaskedCV, job: dict) -> ScoreResult:
    weights = weights_for(job)
    must_score, must_evidence, flags = _skill_score(cv, job.get("must_have", []), "must_have")
    nice_score, nice_evidence, _ = _skill_score(cv, job.get("nice_to_have", []), "nice_to_have")
    experience_score, experience_evidence = _experience_score(cv, job)
    projects_score, projects_evidence = _projects_score(cv, job)
    education_score, education_evidence = _education_score(cv, job)
    breakdown = {
        "must_have": round(must_score * weights["must_have"], 2),
        "experience": round(experience_score * weights["experience"], 2),
        "nice_to_have": round(nice_score * weights["nice_to_have"], 2),
        "projects": round(projects_score * weights["projects"], 2),
        "education": round(education_score * weights["education"], 2),
    }
    missing = [flag for flag in flags if flag.startswith("missing_must_have:")]
    missing_penalty = MISSING_PENALTY * len(missing)
    total = round(min(100.0, max(0.0, sum(breakdown.values()) - missing_penalty)), 2)
    # a missing mandatory skill is a ceiling, not a veto: the candidate cannot clear the shortlist, and stays
    # ordered against the other candidates who are also missing one
    if missing and MISSING_CAP is not None and total > float(MISSING_CAP):
        total = round(float(MISSING_CAP), 2)
        flags = [*flags, f"capped_at:{MISSING_CAP:g}"]
    evidence = must_evidence + nice_evidence + experience_evidence + projects_evidence + education_evidence
    evidence = [item for item in evidence if item.quote in cv.raw_text]
    return ScoreResult(total=total, breakdown=breakdown, evidence=evidence,
                       flags=sorted(set(flags)), config_version=2)


def skill_gap_report(cv: MaskedCV, job: dict) -> list[dict]:
    gaps = []
    for spec in job.get("must_have", []) + job.get("nice_to_have", []):
        _, quote, in_evidence = _skill_credit(cv, spec)
        if quote is None:
            gaps.append({"skill": spec["skill"], "credit": 0.0,
                         "kind": "missing", "evidence": None})
        elif not in_evidence:
            gaps.append({"skill": spec["skill"], "credit": 0.5,
                         "kind": "listed_only", "evidence": quote})
    return gaps
