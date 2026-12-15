"""Build the RAG index: three collections in the `chunks` table (handbook, job_description, hire_pattern).

* handbook: read from the PDF, split by headings, then into overlapping 1-2 sentence chunks; every chunk keeps its real PAGE and
  SECTION (so answers can cite document + page);
* job_description: per job, chunks prefixed with the job title so similar roles (Data Analyst / Data Scientist / ML Engineer) stay apart;
* hire_pattern: anonymised synthetic profiles of past successful hires (support material for HR, never used for scoring).
Run: python manage.py index   (also done by `seed` and, when the index is empty, at API start-up)
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.embeddings import embed
from app.models import Chunk, Job

ROOT = Path(__file__).resolve().parent.parent.parent
HANDBOOK_PDF = ROOT / "data/handbook/hr_handbook.pdf"
PATTERNS = ROOT / "data/hire_patterns/hire_patterns.json"
HEADING = re.compile(r"^(?P<num>\d{1,2})\.\s+(?P<title>[A-Z][A-Za-z ,&/'()-]{2,60})$")
SUBHEADING = re.compile(r"^(?P<num>\d{1,2}\.\d{1,2})\s+(?P<title>[A-Z][A-Za-z ,&/'()-]{2,60})$")
SKIP = re.compile(r"^(page \d+|.*employee handbook( \|.*)?|internal policy document.*)$", re.IGNORECASE)
SENTENCE_SPLIT = re.compile(r"(?<=[a-z\)]\.)\s+(?=[A-Z])")
MAX_CHARS = 420


@dataclass
class ChunkData:
    doc_type: str
    doc_name: str
    content: str
    section: str | None = None
    page: int | None = None
    job_id: str | None = None

    @property
    def embed_text(self) -> str:
        return f"{self.section or ''}. {self.content}"


def _pieces(sentence: str) -> list[str]:
    """Very long 'sentences' (table rows without a period) are cut on word boundaries."""
    if len(sentence) <= 600:
        return [sentence]
    words, out, cur = sentence.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > 350 and cur:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return out + ([cur] if cur else [])


def _windows(text: str, segments: list[tuple[int, int]]) -> list[tuple[str, int]]:
    sentences = [p for s in SENTENCE_SPLIT.split(text.strip()) for p in _pieces(s.strip()) if p.strip()]
    out, cursor = [], 0
    positions = []
    for s in sentences:
        pos = text.find(s[:40], cursor)
        pos = cursor if pos < 0 else pos
        positions.append(pos)
        cursor = pos + 1
    for i, s in enumerate(sentences):
        page = max((pg for off, pg in segments if off <= positions[i]), default=segments[0][1])
        nxt = sentences[i + 1] if i + 1 < len(sentences) else ""
        out.append((f"{s} {nxt}".strip() if nxt and len(s) + len(nxt) < MAX_CHARS else s, page))
    return out


def chunk_handbook(pdf_path: Path = HANDBOOK_PDF, doc_name: str = "hr_handbook.pdf") -> list[ChunkData]:
    reader = PdfReader(str(pdf_path))
    sections: list[tuple[str, str, list[tuple[int, int]]]] = []  # (label, text, [(offset, page)])
    label, text, segs = "Introduction", "", []

    def flush():
        if text.strip():
            sections.append((label, text, segs))

    for page_no, page in enumerate(reader.pages, 1):
        for raw in (page.extract_text() or "").splitlines():
            line = raw.strip()
            if not line or SKIP.match(line):
                continue
            m = SUBHEADING.match(line) or HEADING.match(line)
            if m:
                flush()
                label = f"{m['num']}{'' if '.' in m['num'] else '.'} {m['title']}".replace("..", ".")
                text, segs = "", []
                continue
            segs.append((len(text), page_no))
            text += line + " "
    flush()
    chunks = []
    for lab, body, segments in sections:
        for content, page in _windows(body, segments):
            chunks.append(ChunkData("handbook", doc_name, content, section=lab, page=page))
    return chunks


def chunk_jobs(db: Session) -> list[ChunkData]:
    chunks = []
    for job in db.scalars(select(Job).order_by(Job.job_id)).all():
        spec, title = job.spec, job.title

        def add(section: str, text: str):
            chunks.append(ChunkData("job_description", f"{job.job_id}.json", f"{title}: {text}", section=section, job_id=job.job_id))

        for content, _ in _windows(spec.get("description_text", ""), [(0, 0)]):
            add("Overview", content)
        add("Responsibilities", "; ".join(spec.get("responsibilities", [])))
        must = [f"{s['skill']} ({', '.join(s['aliases'][:4])})" if s["aliases"] else s["skill"] for s in spec.get("must_have", [])]
        nice = [f"{s['skill']} ({', '.join(s['aliases'][:4])})" if s["aliases"] else s["skill"] for s in spec.get("nice_to_have", [])]
        mandatory = [s["skill"] for s in spec.get("must_have", []) if s.get("mandatory")]
        add("Must-have skills", "; ".join(must) + (f". Mandatory: {', '.join(mandatory)}." if mandatory else ""))
        add("Nice-to-have skills", "; ".join(nice))
        edu = spec.get("education", {})
        add("Requirements", f"at least {spec.get('min_years', 0)} years of experience; {spec.get('seniority', '')} level; "
                            f"education: {edu.get('level', '')} in {', '.join(edu.get('fields', []))}")
    return chunks


def chunk_hire_patterns(path: Path = PATTERNS) -> list[ChunkData]:
    if not path.exists():
        return []
    out = []
    for p in json.loads(path.read_text(encoding="utf-8")):
        out.append(ChunkData("hire_pattern", "hire_patterns.json", p["summary"], section="Past successful hire", job_id=p["job_id"]))
    return out


def index_all(db: Session, handbook_pdf: Path | None = None) -> dict[str, int]:
    pdf = handbook_pdf or HANDBOOK_PDF
    chunks: list[ChunkData] = []
    if pdf.exists():
        chunks += chunk_handbook(pdf, pdf.name)
    chunks += chunk_jobs(db)
    chunks += chunk_hire_patterns()
    from app.rag.corpus import load_corpus  # local import: the corpus module imports ChunkData from here

    chunks += load_corpus()  # the demo company's policy documents (doc_type = policy)
    vectors: list[list[float]] = []
    for i in range(0, len(chunks), 64):
        vectors += embed([c.embed_text for c in chunks[i:i + 64]])
    db.execute(delete(Chunk))
    db.add_all(Chunk(doc_type=c.doc_type, doc_name=c.doc_name, page=c.page, section=c.section, job_id=c.job_id,
                     content=c.content, embedding=v) for c, v in zip(chunks, vectors))
    db.commit()
    counts: dict[str, int] = {}
    for c in chunks:
        counts[c.doc_type] = counts.get(c.doc_type, 0) + 1
    return counts


def chunk_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Chunk)) or 0


def ensure_index(db: Session) -> bool:
    """Index only when the table is empty. Returns True when it indexed."""
    if chunk_count(db) == 0 and HANDBOOK_PDF.exists():
        index_all(db)
        return True
    return False


if __name__ == "__main__":
    from app.db import SessionLocal, init_db
    from app.seed import seed_jobs

    init_db()
    with SessionLocal() as session:
        seed_jobs(session)
        print("indexed:", index_all(session))
