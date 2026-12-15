"""DEV/DEMO ONLY: a rule-based stand-in for the LLM parser, used when LLM_PROVIDER=fake.

It lets the whole flow (upload -> parse -> mask -> status) run on a laptop with no API key. It understands the layout of
our generated sample CVs and is NOT representative of real parsing quality: measure the real parser with
`python -m evaluation.run_parse` once a real LLM is configured.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
PHONE = re.compile(r"(?<!\d)01[0-25]\d{8}(?!\d)")
JOB_LINE = re.compile(r"^(?P<title>[^|]+?)\s*\|\s*(?P<company>[^|]+?)\s*\|\s*(?P<start>\d{4})(?:\s*-\s*(?P<end>\d{4}|Present|حتى الآن))?\s*$")
# Education lines come in two layouts: "Bachelor of Statistics, Cairo University, 2023 (GPA 2.8/4.0)" and the one
# the PDF extractor produces for Arabic and mixed CVs, "بكالوريوس Mathematics ,, جامعة طنطا2024( GPA 3.3/4.0)" /
# "Bachelor of Commerce, ,جامعة المستقبل في مصر2024 (GPA 3.4/4.0)": empty middle segment, and the graduation year
# glued to the institution name. Parsing them line by line instead of with one rigid regex is what keeps an
# Arabic CV from silently losing its whole education block (and the education points with it).
DEGREE_WORDS = (
    ("Ph.D", ("ph.d", "phd", "دكتوراه")),
    ("Master", ("master", "m.sc", "msc", "ماجستير")),
    ("Bachelor", ("bachelor", "b.sc", "bsc", "بكالوريوس", "ليسانس")),
    ("Diploma", ("diploma", "دبلوم")),
)
INSTITUTION_HINT = re.compile(r"university|college|institute|academy|جامعة|كلية|معهد|أكاديمية|اكاديمية", re.IGNORECASE)
YEAR4 = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
GPA = re.compile(r"\(?\s*gpa[^)]*\)?", re.IGNORECASE)
SEGMENT = re.compile(r"\s*[,،]\s*")
LABELS = {"governorate": r"(?:Governorate|المحافظة)", "date_of_birth": r"(?:Date of birth|تاريخ الميلاد)",
          "marital_status": r"(?:Marital status|الحالة الاجتماعية)", "military_status": r"(?:Military service|الموقف من التجنيد)"}


def _degree_of(line: str) -> tuple[str, str] | None:
    """(degree name, the text that follows the degree phrase) for one line, or None."""
    for label, words in DEGREE_WORDS:
        for word in words:
            m = re.search(rf"(?<![A-Za-z\u0600-\u06FF]){re.escape(word)}(?![A-Za-z\u0600-\u06FF])", line, re.IGNORECASE)
            if m:
                rest = re.sub(r"^\s*(?:of|in|في)\s+", "", line[m.end():], flags=re.IGNORECASE)
                return label, rest
    return None


def _education(text: str) -> list[dict]:
    """Every education line, in both layouts (see DEGREE_WORDS above)."""
    education: list[dict] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        found = _degree_of(stripped)
        if not found and not INSTITUTION_HINT.search(stripped):
            continue
        cleaned = GPA.sub(" ", stripped)
        segments = [segment.strip() for segment in SEGMENT.split(cleaned) if segment.strip()]
        institution = next((segment for segment in segments if INSTITUTION_HINT.search(segment)), "")
        institution = YEAR4.sub("", institution).strip(" .,:;-()")
        year = YEAR4.search(cleaned)
        degree, field = (found if found else (None, ""))
        field = SEGMENT.split(field)[0].strip(" .,:;-()") if field else ""
        if not degree and not field:
            continue
        education.append({"degree": degree or "", "field": field, "institution": institution,
                          "year": int(year.group(0)) if year else None})
    return education


SECTION = re.compile(r"^(projects|المشاريع|skills|المهارات|education|التعليم|لتعليم|languages|اللغات|experience|الخبرات|summary|نبذة|"
                     r"personal information|البيانات الشخصية|interests|الهوايات)$", re.IGNORECASE)
PROJECT_HEAD = re.compile(r"^(?:projects|المشاريع)$", re.IGNORECASE)


def _projects(lines: list[str]) -> list[str]:
    """The Projects section as whole entries.

    A project bullet wraps over several lines in the PDFs ("• Sales Performance Dashboard: built with" /
    "Google Analytics, Python, experimentation"), so the continuation lines belong to the bullet above them.
    Without this the scorer's project criterion (20 points) silently reads an empty list on exactly the CVs
    whose projects are laid out that way.
    """
    projects: list[str] = []
    collecting, current = False, []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if SECTION.match(line):
            if current:
                projects.append(" ".join(current))
                current = []
            collecting = bool(PROJECT_HEAD.match(line))
            continue
        if not collecting:
            continue
        if line.startswith("•"):
            if current:
                projects.append(" ".join(current))
            current = [line.lstrip("• ").strip()]
        elif current:
            current.append(line)
    if current:
        projects.append(" ".join(current))
    return [project for project in projects if project]


@lru_cache(maxsize=1)
def _vocabulary() -> list[str]:
    terms: set[str] = set()
    for path in (ROOT / "data/jobs").glob("*.json"):
        spec = json.loads(path.read_text(encoding="utf-8"))
        for skill in spec["must_have"] + spec["nice_to_have"]:
            terms.add(skill["skill"])
            terms.update(skill["aliases"])
    return sorted(terms, key=len, reverse=True)


def _skills(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)  # a skill name may be wrapped over two lines in a PDF
    # ASCII-only boundaries: in Arabic CVs a skill is often glued to the previous Arabic word (e.g. "باستخدامPython")
    return [t for t in _vocabulary() if re.search(rf"(?<![A-Za-z0-9_]){re.escape(t)}(?![A-Za-z0-9_])", flat, re.IGNORECASE)]


def fake_extraction(system: str, user: str) -> dict:
    text = user.split("<<<CV", 1)[-1].rsplit("CV>>>", 1)[0].strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    first = lines[0] if lines else ""
    name = first if (len(first) <= 40 and not re.search(r"[\d@|:]", first)) else None
    email, phone = EMAIL.search(text), PHONE.search(text)
    out: dict = {"name": name, "email": email.group(0) if email else None, "phone": phone.group(0) if phone else None}
    for key, label in LABELS.items():
        m = re.search(rf"^{label}\s*:\s*(.+)$", text, re.MULTILINE)
        out[key] = m.group(1).strip() if m else None
    experience, current = [], None
    for ln in lines:
        if SECTION.match(ln):
            current = None  # a new section ends the experience block: its bullets are not experience bullets
            continue
        m = JOB_LINE.match(ln)
        if m:
            end = m.group("end")
            current = {"title": m.group("title"), "company": m.group("company"), "start_year": int(m.group("start")),
                       "end_year": int(end) if end and end.isdigit() else None, "bullets": []}
            experience.append(current)
        elif current is not None and ln.startswith("•"):
            current["bullets"].append(ln.lstrip("• ").strip())
        elif current is not None and current["bullets"]:
            # a wrapped bullet: the continuation belongs to the bullet above it
            current["bullets"][-1] = current["bullets"][-1] + " " + ln
    education = _education(text)
    out.update(skills=_skills(text), experience=experience, education=education, projects=_projects(lines), languages=[])
    return out
