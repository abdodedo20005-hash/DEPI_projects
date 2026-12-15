from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log_event
from app.contracts import MaskedCV, score_candidate
from app.db import get_db
from app.models import Application, AuditLog, CandidateProfile, Job, Score, StatusHistory, User
from app.role_workflow import confirm_hire
from app.schemas import ApplicationOut, AuditOut
from app.security import require_role
from app.status import can_transition

router = APIRouter(prefix="/hr", tags=["hr"])
HRUser = Annotated[User, Depends(require_role("hr", "admin"))]

PIPELINE = ["applied", "parsed", "parse_failed", "screened", "hr_review", "shortlisted",
            "interview", "interviewed", "offer", "hired", "rejected"]


class RejectIn(BaseModel):
    reason: str = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def reason_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A rejection reason is required")
        return value


@router.get("/ping")
def ping(user: HRUser):
    return {"ok": True, "role": user.role}


@router.get("/applications", response_model=list[ApplicationOut])
def all_applications(user: HRUser, db: Annotated[Session, Depends(get_db)], job_id: str | None = None,
                     status: str | None = None, limit: int = Query(100, le=500)):
    q = select(Application).order_by(Application.created_at.desc()).limit(limit)
    if job_id:
        q = q.where(Application.job_id == job_id)
    if status:
        q = q.where(Application.status == status)
    return db.scalars(q).all()


def _load_job(job_id: str, db: Session) -> dict:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job.spec


def _store_score(db: Session, application_id: int, result) -> None:
    """Keep one score row per application (the newest rubric wins) instead of appending a row on every call."""
    row = db.scalar(select(Score).where(Score.application_id == application_id).order_by(Score.id.desc()).limit(1))
    evidence = [item.model_dump(mode="json") for item in result.evidence]
    if row is None:
        db.add(Score(application_id=application_id, total=result.total, breakdown=result.breakdown,
                     evidence=evidence, flags=result.flags, config_version=result.config_version))
    else:
        row.total, row.breakdown, row.evidence = result.total, result.breakdown, evidence
        row.flags, row.config_version = result.flags, result.config_version


@router.post("/applications/{application_id}/score")
def score_application(application_id: int, user: HRUser, db: Annotated[Session, Depends(get_db)]):
    application = db.get(Application, application_id)
    profile = db.get(CandidateProfile, application_id)
    if application is None or profile is None or profile.masked_json is None:
        raise HTTPException(404, "Application or masked profile not found")
    result = score_candidate(MaskedCV.model_validate(profile.masked_json), _load_job(application.job_id, db))
    _store_score(db, application_id, result)
    log_event(db, action="application_scored", entity="application", entity_id=application_id, actor=user,
              details={"total": result.total, "config_version": result.config_version}, commit=False)
    db.commit()
    return result.model_dump(mode="json")


@router.get("/jobs/{job_id}/ranking")
def ranking_by_job(job_id: str, user: HRUser, db: Annotated[Session, Depends(get_db)]):
    """Ranked candidates for one job, always scored with the current rubric and the current masked profile."""
    job = _load_job(job_id, db)
    applications = db.scalars(select(Application).where(Application.job_id == job_id)).all()
    ranked = []
    for application in applications:
        profile = db.get(CandidateProfile, application.id)
        if profile is None or profile.masked_json is None:
            continue
        result = score_candidate(MaskedCV.model_validate(profile.masked_json), job)
        ranked.append({"application_id": application.id, "candidate_id": application.candidate_id,
                       "status": application.status, "hr_decision": application.hr_decision,
                       "parse_status": profile.parse_status, **result.model_dump(mode="json")})
    ranked.sort(key=lambda row: (-row["total"], row["application_id"]))
    for position, row in enumerate(ranked, 1):
        row["rank"] = position
    return ranked


@router.get("/applications/compare")
def compare_applications(application_id: int, other_application_id: int, user: HRUser,
                         db: Annotated[Session, Depends(get_db)]):
    rows = []
    for app_id in (application_id, other_application_id):
        application = db.get(Application, app_id)
        profile = db.get(CandidateProfile, app_id)
        if application is None or profile is None or profile.masked_json is None:
            raise HTTPException(404, f"Application {app_id} or masked profile not found")
        result = score_candidate(MaskedCV.model_validate(profile.masked_json),
                                 _load_job(application.job_id, db))
        rows.append({"application_id": app_id, "job_id": application.job_id,
                     "status": application.status, **result.model_dump(mode="json")})
    return {"candidates": rows}


@router.post("/applications/{application_id}/approve")
def approve_application(application_id: int, user: HRUser, db: Annotated[Session, Depends(get_db)]):
    application = db.get(Application, application_id, with_for_update=True)
    if application is None:
        raise HTTPException(404, "Application not found")
    already_shortlisted = application.status == "shortlisted"  # the pipeline already shortlisted it: HR confirms
    if not already_shortlisted:
        allowed, message = can_transition(application.status, "shortlisted", user.role)
        if not allowed:
            raise HTTPException(409, message)
        application.status = "shortlisted"
        db.add(StatusHistory(application_id=application_id, status="shortlisted",
                             actor_id=user.id, actor_role=user.role, note="approved by HR"))
    application.hr_decision = "approved"
    application.hr_decision_by = user.id
    application.hr_decision_at = datetime.now(timezone.utc)
    log_event(db, action="application_approved", entity="application", entity_id=application_id,
              actor=user, details={"already_shortlisted": already_shortlisted}, commit=False)
    db.commit()
    return {"application_id": application_id, "status": application.status, "hr_decision": application.hr_decision}


@router.post("/applications/{application_id}/reject")
def reject_application(application_id: int, body: RejectIn, user: HRUser,
                       db: Annotated[Session, Depends(get_db)]):
    application = db.get(Application, application_id, with_for_update=True)
    if application is None:
        raise HTTPException(404, "Application not found")
    allowed, message = can_transition(application.status, "rejected", user.role, body.reason)
    if not allowed:
        raise HTTPException(409, message)
    application.status = "rejected"
    application.hr_decision = "rejected"
    application.hr_decision_by = user.id
    application.hr_decision_reason = body.reason
    application.hr_decision_at = datetime.now(timezone.utc)
    db.add(StatusHistory(application_id=application_id, status="rejected",
                         actor_id=user.id, actor_role=user.role, note="HR rejection"))
    log_event(db, action="application_rejected", entity="application", entity_id=application_id,
              actor=user, details={"has_reason": True}, commit=False)
    db.commit()
    return {"application_id": application_id, "status": application.status}


@router.post("/applications/{application_id}/confirm-hire")
def confirm_application_hire(application_id: int, user: HRUser, db: Annotated[Session, Depends(get_db)]):
    confirm_hire(db, user, application_id)
    return {"application_id": application_id, "status": "hired"}


@router.get("/audit", response_model=list[AuditOut])
def audit_log(user: HRUser, db: Annotated[Session, Depends(get_db)], action: str | None = None,
              limit: int = Query(100, le=500)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if action:
        q = q.where(AuditLog.action == action)
    return db.scalars(q).all()


@router.get("/metrics")
def metrics(user: HRUser, db: Annotated[Session, Depends(get_db)], days: int = Query(30, ge=1, le=365)):
    """Dashboard numbers for HR: the funnel, screening volume per day, and the median time from application to interview.

    Everything is computed from applications + status_history, so the numbers cannot drift from the audit trail.
    """
    applications = db.scalars(select(Application)).all()
    history = db.scalars(select(StatusHistory).order_by(StatusHistory.application_id, StatusHistory.created_at)).all()

    funnel_counts: dict[str, int] = {}
    for application in applications:
        funnel_counts[application.status] = funnel_counts.get(application.status, 0) + 1
    reached = {status: 0 for status in PIPELINE}
    for application in applications:  # "reached" = at some point in its history, so the funnel only narrows
        seen = {item.status for item in history if item.application_id == application.id} | {application.status}
        for status in PIPELINE:
            if status in seen:
                reached[status] += 1

    now = datetime.now(timezone.utc)
    first_day = now.date() - timedelta(days=days - 1)  # the window ENDS today, so today's applications are counted
    start = datetime(first_day.year, first_day.month, first_day.day, tzinfo=timezone.utc)
    volume = {first_day + timedelta(days=offset): 0 for offset in range(days)}
    for application in applications:
        created = application.created_at
        created = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
        if created >= start:
            key = created.date()
            if key in volume:
                volume[key] += 1

    durations: list[float] = []
    per_application: dict[int, list[StatusHistory]] = {}
    for item in history:
        per_application.setdefault(item.application_id, []).append(item)
    for rows in per_application.values():
        first = next((row for row in rows if row.status == "applied"), rows[0] if rows else None)
        hired = next((row for row in rows if row.status in ("interview", "interviewed", "offer")), None)
        if first is None or hired is None:
            continue
        a = first.created_at if first.created_at.tzinfo else first.created_at.replace(tzinfo=timezone.utc)
        b = hired.created_at if hired.created_at.tzinfo else hired.created_at.replace(tzinfo=timezone.utc)
        if b >= a:
            durations.append((b - a).total_seconds() / 3600)

    profiles = db.scalars(select(CandidateProfile)).all()
    flagged = {"possible_injection": 0, "hidden_text": 0, "duplicate_cv": 0, "incomplete_cv": 0}
    for profile in profiles:
        for flag in (profile.flags or []):
            if flag in flagged:
                flagged[flag] += 1

    total = len(applications)
    interviewed = reached["interview"] + reached["interviewed"] + reached["offer"]
    return {
        "generated_at": now.isoformat(),
        "window_days": days,
        "totals": {
            "applications": total,
            "candidates": len({application.candidate_id for application in applications}),
            "jobs_with_applications": len({application.job_id for application in applications}),
            "parsed_profiles": sum(1 for profile in profiles if profile.parse_status == "parsed"),
            "shortlisted": reached["shortlisted"],
            "interviewed": interviewed,
            "rejected": reached["rejected"],
            "shortlist_rate": round(reached["shortlisted"] / total, 3) if total else 0.0,
            "interview_rate": round(interviewed / total, 3) if total else 0.0,
        },
        "funnel": [{"status": status, "now": funnel_counts.get(status, 0), "reached": reached[status]}
                   for status in PIPELINE],
        "volume": [{"date": day.isoformat(), "applications": count} for day, count in sorted(volume.items())],
        "time_to_interview_hours": {
            "median": round(median(durations), 1) if durations else None,
            "average": round(sum(durations) / len(durations), 1) if durations else None,
            "sample": len(durations),
        },
        "flags": flagged,
        "note": "Synthetic demo data. Counts come from applications and status_history.",
    }
