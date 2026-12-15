from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.contracts import FileValidationError
from app.db import get_db
from app.agents.graph import PipelineError, run_application_pipeline
from app.ingest.service import NotUploadable, ingest_cv
from app.models import Application, AuditLog, CandidateProfile, Job, StatusHistory, User
from app.schemas import ApplicationCreate, ApplicationOut
from app.security import get_accessible_application, require_role

router = APIRouter(prefix="/applications", tags=["applications"])


@router.post("", response_model=ApplicationOut, status_code=201)
def create_application(body: ApplicationCreate, user: Annotated[User, Depends(require_role("candidate"))],
                       db: Annotated[Session, Depends(get_db)]):
    """Foundation version: creates the application record. CV upload/parsing is added by module A."""
    if db.get(Job, body.job_id) is None:
        raise HTTPException(404, "Job not found")
    if db.scalar(select(Application).where(Application.candidate_id == user.id, Application.job_id == body.job_id)):
        raise HTTPException(409, "You already applied to this job")
    app = Application(candidate_id=user.id, job_id=body.job_id, status="applied")
    db.add(app)
    db.flush()
    db.add(StatusHistory(application_id=app.id, status="applied", actor_id=user.id, actor_role=user.role))
    log_event(db, action="application_created", entity="application", entity_id=app.id, actor=user,
              details={"job_id": body.job_id}, commit=False)
    db.commit()
    return app


@router.get("/mine", response_model=list[ApplicationOut])
def my_applications(user: Annotated[User, Depends(require_role("candidate"))],
                    db: Annotated[Session, Depends(get_db)]):
    return db.scalars(select(Application).where(Application.candidate_id == user.id)
                      .order_by(Application.created_at.desc())).all()


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(app: Annotated[Application, Depends(get_accessible_application)]):
    return app


@router.get("/{application_id}/agents")
def agent_trace(application_id: int, user: Annotated[User, Depends(require_role("hr", "admin"))],
                db: Annotated[Session, Depends(get_db)]):
    """What each of the six agents reported for this application, plus the orchestrator's decision (HR/admin only).

    The same rows the audit log holds, grouped in one place so a reviewer can see why a candidate was routed where
    they were. No personal data is in them: the reports carry scores, signal names and field names only.
    """
    app = db.get(Application, application_id)
    if app is None:
        raise HTTPException(404, "Application not found")
    rows = db.scalars(select(AuditLog)
                      .where(AuditLog.action.in_(("agent_report", "application_screened")),
                             AuditLog.entity == "application", AuditLog.entity_id == str(application_id))
                      .order_by(AuditLog.id)).all()
    return {"application_id": application_id, "status": app.status,
            "runs": [{"action": row.action, "at": row.created_at, "details": row.details} for row in rows]}


@router.get("/{application_id}/status")
def application_status(application_id: int,
                       app: Annotated[Application, Depends(get_accessible_application)],
                       db: Annotated[Session, Depends(get_db)]):
    history = db.scalars(select(StatusHistory).where(StatusHistory.application_id == application_id)
                         .order_by(StatusHistory.created_at.asc())).all()
    return {"application_id": application_id, "status": app.status,
            "history": [{"status": item.status, "created_at": item.created_at,
                         "actor_role": item.actor_role, "note": item.note} for item in history]}


class CVUploadOut(BaseModel):
    application_id: int
    status: str
    parse_status: str


@router.post("/{application_id}/cv", response_model=CVUploadOut)
def upload_cv(application_id: int, file: UploadFile, user: Annotated[User, Depends(require_role("candidate"))],
              db: Annotated[Session, Depends(get_db)]):
    """The candidate who owns the application uploads a PDF/DOCX CV; it is validated, parsed and masked."""
    app = db.get(Application, application_id)
    if app is None or app.candidate_id != user.id:
        if app is not None:
            log_event(db, action="access_denied", entity=f"application:{application_id}", actor=user, details={"reason": "not_owner"})
        raise HTTPException(404, "Application not found")
    content = file.file.read(settings.max_upload_mb * 1024 * 1024 + 1)  # never read more than the limit + 1 byte
    try:
        profile = ingest_cv(db, app, user, file.filename or "cv", content)
    except FileValidationError as exc:
        log_event(db, action="cv_rejected", entity="application", entity_id=app.id, actor=user, details={"code": exc.code})
        raise HTTPException(422, {"code": exc.code, "message": exc.message}) from exc
    except NotUploadable as exc:
        raise HTTPException(409, str(exc)) from exc
    if profile.parse_status == "parsed":
        try:  # the orchestrator scores the CV and routes it: shortlisted (high score) or hr_review (never rejected)
            run_application_pipeline(db, app.id)
        except (PipelineError, ValueError) as exc:
            log_event(db, action="pipeline_failed", entity="application", entity_id=app.id, actor=user,
                      details={"error": type(exc).__name__})
        db.refresh(app)
    return CVUploadOut(application_id=app.id, status=app.status, parse_status=profile.parse_status)


class ProfileOut(BaseModel):
    application_id: int
    parse_status: str
    flags: list[str]
    masked: dict | None
    original: dict | None = None  # only with include_pii=true (HR/admin) and every use is audited


@router.get("/{application_id}/profile", response_model=ProfileOut)
def get_profile(application_id: int, user: Annotated[User, Depends(require_role("hr", "admin"))],
                db: Annotated[Session, Depends(get_db)], include_pii: bool = False):
    app = db.get(Application, application_id)
    profile = db.get(CandidateProfile, application_id)
    if app is None or profile is None:
        raise HTTPException(404, "Profile not found")
    if include_pii:
        log_event(db, action="pii_viewed", entity="application", entity_id=application_id, actor=user)
    return ProfileOut(application_id=application_id, parse_status=profile.parse_status, flags=profile.flags or [],
                      masked=profile.masked_json, original=profile.parsed_json if include_pii else None)
