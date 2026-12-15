"""Ingest service: one call that takes an uploaded CV from 'applied' to 'parsed' (or 'parse_failed').

validate -> save file -> extract text -> parse (LLM) -> mask -> store profile -> move status -> audit.
Personal data never goes into audit details; the original (unmasked) profile is stored for HR/admin only.
"""
import hashlib
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.cv_storage import save_cv
from app.ingest.extract import extract_text
from app.ingest.mask import mask_pii
from app.ingest.parse import parse_cv
from app.ingest.validate import validate_file
from app.ingest.fake_detector import detect_fake_cv
from app.llm import LLMError
from app.models import Application, CandidateProfile, StatusHistory, User
from app.status import can_transition


class NotUploadable(ValueError):
    """The application is not in a state that accepts a CV (already processed)."""


def _safe_name(filename: str) -> str:
    return re.sub(r"[^\w.\- ]", "_", Path(filename).name)[:120] or "cv"


def _move(db: Session, app: Application, new_status: str, user: User, note: str = "") -> None:
    ok, msg = can_transition(app.status, new_status, "system")
    if not ok:
        raise NotUploadable(msg)
    app.status = new_status
    db.add(StatusHistory(application_id=app.id, status=new_status, actor_id=user.id, actor_role="system", note=note))


def ingest_cv(db: Session, app: Application, user: User, filename: str, content: bytes) -> CandidateProfile:
    """Raises FileValidationError (bad file) or NotUploadable (wrong status). A parser failure is NOT an exception:
    the application becomes 'parse_failed' so the candidate can try again."""
    if app.status not in ("applied", "parse_failed"):
        raise NotUploadable(f"this application is already '{app.status}' and cannot receive a new CV")
    kind = validate_file(filename, content)  # raises FileValidationError
    sha = hashlib.sha256(content).hexdigest()
    if settings.use_supabase:
        cv = save_cv(db, user, filename, content, kind, application_id=app.id)
        # File uploads complete outside the application transaction. Re-check after locking the row.
        db.refresh(app, with_for_update=True)
        if app.status not in ("applied", "parse_failed"):
            raise NotUploadable(f"this application is already '{app.status}' and cannot receive a new CV")
        path = cv.storage_path
    else:
        folder = Path(settings.upload_dir)
        folder.mkdir(parents=True, exist_ok=True)
        local_path = folder / f"app{app.id}_{sha[:16]}.{kind}"
        local_path.write_bytes(content)
        path = str(local_path)
    app.cv_filename, app.cv_sha256, app.cv_path = _safe_name(filename), sha, path
    if app.status == "parse_failed":
        _move(db, app, "applied", user, "new CV uploaded")

    profile = db.get(CandidateProfile, app.id) or CandidateProfile(application_id=app.id)
    flags: list[str] = []
    if db.scalar(select(Application.id).where(Application.cv_sha256 == sha, Application.id != app.id).limit(1)):
        flags.append("duplicate_cv")
    try:
        extracted = extract_text(filename, content)
        parsed = parse_cv(extracted.text)
        if not parsed.skills and not parsed.experience:
            flags.append("incomplete_cv")
        parsed.flags = sorted(set(parsed.flags) | set(extracted.flags) | set(flags)
                              | set(detect_fake_cv(extracted.text, parsed)))
        masked = mask_pii(parsed)
        profile.parse_status, profile.flags = "parsed", parsed.flags
        profile.parsed_json, profile.masked_json = parsed.model_dump(mode="json"), masked.model_dump(mode="json")
        _move(db, app, "parsed", user)
        log_event(db, action="cv_parsed", entity="application", entity_id=app.id, actor=user,
                  details={"sha256": sha[:12], "type": kind, "flags": parsed.flags, "skills_found": len(parsed.skills)}, commit=False)
    except (LLMError, ValueError, KeyError) as exc:
        profile.parse_status, profile.flags = "parse_failed", sorted(set(flags))
        profile.parsed_json = profile.masked_json = None
        _move(db, app, "parse_failed", user, "parser error")
        log_event(db, action="cv_parse_failed", entity="application", entity_id=app.id, actor=user,
                  details={"sha256": sha[:12], "error": type(exc).__name__}, commit=False)
    db.add(profile)
    db.commit()
    return profile
