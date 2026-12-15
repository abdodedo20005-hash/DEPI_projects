"""Candidate CV library and recruiter access to private files."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.contracts import FileValidationError
from app.cv_storage import SIGNED_URL_SECONDS, delete_cv_object, save_cv, signed_download
from app.db import get_db
from app.ingest.validate import validate_file
from app.models import CV, User
from app.security import require_role

router = APIRouter(tags=["CVs"])
Database = Annotated[Session, Depends(get_db)]
Candidate = Annotated[User, Depends(require_role("candidate"))]
Recruiter = Annotated[User, Depends(require_role("hr", "admin"))]
Admin = Annotated[User, Depends(require_role("admin"))]


class CVOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    candidate_id: int
    application_id: int | None
    file_name: str
    file_type: str
    file_size: int
    created_at: datetime


class CVDownload(CVOut):
    download_url: str
    expires_in: int


def _list(db: Session, user: User, offset: int) -> list[CV]:
    statement = select(CV).where(CV.status == "ready")
    if user.role == "candidate":
        statement = statement.where(CV.candidate_id == user.id)
    return list(db.scalars(statement.order_by(CV.created_at.desc(), CV.id).offset(offset).limit(100)))


def _lookup(db: Session, user: User, cv_id: UUID, *, deleting: bool = False) -> CV:
    cv = db.get(CV, cv_id, with_for_update=deleting)
    if cv is None or (user.role == "candidate" and cv.candidate_id != user.id):
        if cv is not None:
            log_event(db, action="access_denied", entity="cv", entity_id=str(cv_id), actor=user,
                      details={"reason": "not_owner"})
        raise HTTPException(404, "CV not found")
    if cv.status != "ready" and not (deleting and cv.status == "deleting"):
        raise HTTPException(404, "CV not found")
    return cv


def _download(db: Session, user: User, cv_id: UUID) -> CVDownload:
    cv = _lookup(db, user, cv_id)
    url = signed_download(cv)
    log_event(db, action="cv_download_requested", entity="cv", entity_id=str(cv_id), actor=user)
    return CVDownload(**CVOut.model_validate(cv).model_dump(), download_url=url, expires_in=SIGNED_URL_SECONDS)


@router.post("/candidate/cvs", response_model=CVOut, status_code=201)
def upload(file: UploadFile, user: Candidate, db: Database):
    filename = file.filename or "cv"
    content = file.file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    try:
        kind = validate_file(filename, content)
    except FileValidationError as exc:
        raise HTTPException(422, {"code": exc.code, "message": exc.message}) from exc
    cv = save_cv(db, user, filename, content, kind)
    log_event(db, action="cv_uploaded", entity="cv", entity_id=str(cv.id), actor=user)
    return cv


@router.get("/candidate/cvs", response_model=list[CVOut])
def candidate_list(user: Candidate, db: Database, offset: int = Query(0, ge=0)):
    return _list(db, user, offset)


@router.get("/hr/cvs", response_model=list[CVOut])
def hr_list(user: Recruiter, db: Database, offset: int = Query(0, ge=0)):
    return _list(db, user, offset)


@router.get("/admin/cvs", response_model=list[CVOut])
def admin_list(user: Admin, db: Database, offset: int = Query(0, ge=0)):
    return _list(db, user, offset)


@router.get("/candidate/cvs/{cv_id}", response_model=CVDownload)
def candidate_detail(cv_id: UUID, user: Candidate, db: Database):
    return _download(db, user, cv_id)


@router.get("/hr/cvs/{cv_id}", response_model=CVDownload)
def hr_detail(cv_id: UUID, user: Recruiter, db: Database):
    return _download(db, user, cv_id)


def _remove(cv_id: UUID, user: User, db: Session) -> None:
    cv = _lookup(db, user, cv_id, deleting=True)
    if cv.application_id is not None:
        raise HTTPException(409, "This CV is retained with its application")
    cv.status = "deleting"
    db.commit()
    delete_cv_object(cv)
    statement = delete(CV).where(CV.id == cv_id, CV.status == "deleting")
    if db.execute(statement).rowcount:
        log_event(db, action="cv_deleted", entity="cv", entity_id=str(cv_id), actor=user, commit=False)
    db.commit()


@router.delete("/candidate/cvs/{cv_id}", status_code=204)
def candidate_remove(cv_id: UUID, user: Candidate, db: Database):
    _remove(cv_id, user, db)


@router.delete("/admin/cvs/{cv_id}", status_code=204)
def admin_remove(cv_id: UUID, user: Admin, db: Database):
    _remove(cv_id, user, db)
