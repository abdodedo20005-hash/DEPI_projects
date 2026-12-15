"""Module A, step 2: turn a validated PDF/DOCX into plain text, and detect hidden text (a prompt-injection trick).

* PDF text comes from pypdf (it keeps Arabic in logical order; pdfplumber/pdfminer return it reversed).
* pdfplumber is used only to find hidden characters: white text or tiny text (< 3 pt). Hidden text is REMOVED from the
  returned text (the AI must never read what a human reviewer cannot see) and the CV gets the flag 'hidden_text'.
"""
import io
import re
from dataclasses import dataclass, field

from pypdf import PdfReader

from app.ingest.injection import detect_injection

TINY_PT = 3
HIDDEN_MIN_CHARS = 10


@dataclass
class Extracted:
    text: str
    flags: list[str] = field(default_factory=list)


def _is_white(color) -> bool:
    if color is None:
        return False
    if isinstance(color, (int, float)):
        color = (color,)
    vals = list(color)
    if len(vals) in (1, 3):  # gray / RGB: white = all components 1
        return all(v >= 0.99 for v in vals)
    if len(vals) == 4:  # CMYK: white = no ink
        return all(v <= 0.01 for v in vals)
    return False


def _hidden_pdf_text(content: bytes) -> str:
    import pdfplumber

    hidden = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages[:15]:
            for ch in page.chars:
                if ch.get("size", 10) < TINY_PT or _is_white(ch.get("non_stroking_color")):
                    hidden.append(ch["text"])
    return "".join(hidden)


def _remove_hidden(text: str, hidden: str) -> str:
    tokens = hidden.split()
    if not tokens:
        return text
    pattern = r"\s*".join(re.escape(t) for t in tokens)
    return re.sub(pattern, " ", text)


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _extract_pdf(content: bytes) -> Extracted:
    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted:
        reader.decrypt("")
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    flags = []
    hidden = _hidden_pdf_text(content)
    if len(hidden.strip()) >= HIDDEN_MIN_CHARS:
        flags.append("hidden_text")
        text = _remove_hidden(text, hidden)
    # The injection detector sees what an attacker wrote, including text a human reviewer cannot see:
    # the hidden payload is removed from the text the LLM reads, but it still has to raise a flag.
    if detect_injection(text + "\n" + hidden):
        flags.append("possible_injection")
    return Extracted(_tidy(text), flags)


def _run_is_hidden(run) -> bool:
    font = run.font
    if font.hidden:
        return True
    if font.size is not None and font.size.pt < TINY_PT:
        return True
    rgb = font.color.rgb if font.color is not None and font.color.type is not None else None
    return rgb is not None and str(rgb).upper() == "FFFFFF"


def _extract_docx(content: bytes) -> Extracted:
    from docx import Document

    doc = Document(io.BytesIO(content))
    paragraphs = list(doc.paragraphs)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs.extend(cell.paragraphs)
    lines, hidden_chars, hidden_text, visible_text = [], 0, [], []
    for p in paragraphs:
        visible = []
        for run in p.runs:
            if _run_is_hidden(run):
                hidden_chars += len(run.text.strip())
                hidden_text.append(run.text)
            else:
                visible.append(run.text)
                visible_text.append(run.text)
        line = "".join(visible).strip()
        if line:
            lines.append(line)
    flags = ["hidden_text"] if hidden_chars >= HIDDEN_MIN_CHARS else []
    if detect_injection(" ".join(visible_text) + "\n" + " ".join(hidden_text)):
        flags.append("possible_injection")
    return Extracted(_tidy("\n".join(lines)), flags)


def extract_text(filename: str, content: bytes) -> Extracted:
    """Call validate_file first; this function assumes a valid, readable PDF or DOCX."""
    return _extract_docx(content) if filename.lower().endswith(".docx") else _extract_pdf(content)
