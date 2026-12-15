"""Module A, step 1: decide whether an uploaded file is a usable CV (requirement R1).

Contract: app.contracts.validate_file(filename, content) -> 'pdf' | 'docx', or raises FileValidationError.
Checks run in this order (cheap first); the codes match data/cvs/invalid/expected_errors.json.
"""
import io
import zipfile

from pypdf import PdfReader

from app.config import settings
from app.contracts import FileValidationError

MIN_TEXT_CHARS = 50  # fewer characters than this = scanned image / empty document


def _extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _validate_pdf(content: bytes) -> None:
    if not content.startswith(b"%PDF"):
        raise FileValidationError("wrong_file_type", "The file is named .pdf but its content is not a PDF.")
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted and reader.decrypt("") == 0:  # 0 = the empty password does not open it
            raise FileValidationError("password_protected", "The PDF is password protected. Upload an unlocked copy.")
        text = "".join((page.extract_text() or "") for page in reader.pages)
    except FileValidationError:
        raise
    except Exception as exc:  # pypdf raises many different errors for damaged files
        raise FileValidationError("corrupt_pdf", "The PDF is damaged and cannot be read.") from exc
    if len(text.strip()) < MIN_TEXT_CHARS:
        raise FileValidationError("no_text_layer", "The PDF has no readable text (probably a scan). Upload a text-based PDF.")


def _validate_docx(content: bytes) -> None:
    from docx import Document

    if not content.startswith(b"PK"):
        raise FileValidationError("wrong_file_type", "The file is named .docx but its content is not a Word document.")
    try:
        doc = Document(io.BytesIO(content))
        text = "\n".join(p.text for p in doc.paragraphs)
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    text += "\n" + cell.text
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise FileValidationError("wrong_file_type", "The Word document is damaged or not a real .docx file.") from exc
    if len(text.strip()) < MIN_TEXT_CHARS:
        raise FileValidationError("no_text_layer", "The document has no readable text.")


def validate_file(filename: str, content: bytes) -> str:
    if not content:
        raise FileValidationError("empty_file", "The file is empty.")
    limit = settings.max_upload_mb * 1024 * 1024
    if len(content) > limit:
        raise FileValidationError("too_large", f"The file is larger than {settings.max_upload_mb} MB.")
    ext = _extension(filename)
    if ext not in ("pdf", "docx"):
        raise FileValidationError("unsupported_extension", "Only PDF and DOCX files are accepted.")
    (_validate_pdf if ext == "pdf" else _validate_docx)(content)
    return ext
