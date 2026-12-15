"""The demo company's policy corpus: markdown documents under data/knowledge/policy/.

One file per policy area. Chunking is structure-aware: every chunk keeps its heading path (document > section >
subsection) so an answer can cite the exact section, a table is never split from its header row, and a paragraph is
never cut mid-sentence. The company is fictional (see the note at the top of every document).
"""
import re
from pathlib import Path

from app.rag.index import ChunkData

ROOT = Path(__file__).resolve().parent.parent.parent
POLICY_DIR = ROOT / "data/knowledge/policy"
MAX_CHARS = 700
TABLE_ROWS_PER_CHUNK = 10
H1 = re.compile(r"^#\s+(?P<title>.+)$")
H2 = re.compile(r"^##\s+(?P<title>.+)$")
H3 = re.compile(r"^###\s+(?P<title>.+)$")
SENTENCE = re.compile(r"(?<=[.!?])\s+")
BLOCKQUOTE = re.compile(r"^>\s?")


def _clean_heading(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().rstrip(":")


def _section_label(path: list[str], document: str) -> str:
    """'Document > 2. Annual leave > 2.2 Carry-over', trimmed to the 255 characters the column allows."""
    parts = [document] + [p for p in path if p]
    label = " > ".join(parts)
    while len(label) > 250 and len(parts) > 1:
        parts.pop(1)  # drop the highest-level section first, keep the document and the leaf
        label = " > ".join(parts)
    return label[:255]


def _split_paragraph(text: str) -> list[str]:
    text = text.strip()
    if len(text) <= MAX_CHARS:
        return [text]
    out, current = [], ""
    for sentence in SENTENCE.split(text):
        if len(current) + len(sentence) + 1 > MAX_CHARS and current:
            out.append(current.strip())
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    return out + ([current.strip()] if current.strip() else [])


def _table_chunks(rows: list[str]) -> list[str]:
    if len(rows) <= TABLE_ROWS_PER_CHUNK + 2:  # header, separator, rows
        return ["\n".join(rows)]
    header, separator, body = rows[0], rows[1], rows[2:]
    out = []
    for start in range(0, len(body), TABLE_ROWS_PER_CHUNK):
        out.append("\n".join([header, separator, *body[start:start + TABLE_ROWS_PER_CHUNK]]))
    return out


def parse_document(path: Path) -> list[ChunkData]:
    title = path.stem
    stack: list[str] = []
    chunks: list[ChunkData] = []
    buffer: list[str] = []
    table: list[str] = []
    current_level = 0

    def section() -> str:
        return _section_label(stack, title)

    def flush_text() -> None:
        nonlocal buffer
        text = " ".join(line.strip() for line in buffer if line.strip())
        for piece in _split_paragraph(text):
            if piece:
                chunks.append(ChunkData(doc_type="policy", doc_name=path.name, content=piece, section=section()))
        buffer = []

    def flush_table() -> None:
        nonlocal table
        for piece in _table_chunks(table):
            chunks.append(ChunkData(doc_type="policy", doc_name=path.name, content=piece, section=section()))
        table = []

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("|"):
            flush_text()
            table.append(stripped)
            continue
        if table:
            flush_table()
        if not stripped:
            flush_text()
            continue
        match = H1.match(stripped) or H2.match(stripped) or H3.match(stripped)
        if match:
            flush_text()
            level = 1 if H1.match(stripped) else 2 if H2.match(stripped) else 3
            heading = _clean_heading(match.group("title"))
            if level == 1:
                title = heading or title
                stack = []
            elif level == 2:
                stack = [heading]
            else:
                stack = stack[:1] + [heading]
            continue
        if stripped.startswith(">"):
            # the "fictional demo employer" note is metadata, not policy content: keep it out of retrieval
            continue
        buffer.append(BLOCKQUOTE.sub("", stripped))
    flush_text()
    flush_table()
    return [c for c in chunks if c.content.strip()]


def load_corpus(directory: Path | None = None) -> list[ChunkData]:
    directory = directory or POLICY_DIR
    if not directory.is_dir():
        return []
    out: list[ChunkData] = []
    for path in sorted(directory.glob("*.md")):
        out.extend(parse_document(path))
    return out


def corpus_documents(directory: Path | None = None) -> list[Path]:
    directory = directory or POLICY_DIR
    return sorted(directory.glob("*.md")) if directory.is_dir() else []
