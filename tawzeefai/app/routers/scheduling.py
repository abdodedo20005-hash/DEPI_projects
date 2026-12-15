from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log_event
from app.db import get_db
from app.models import Application, InterviewSlot, User
from app.scheduling.email import get_email_sender
from app.scheduling.slots import SlotUnavailable, as_utc, book_slot, list_free_slots
from app.security import get_accessible_application, require_role

router = APIRouter(tags=["scheduling"])


class BookIn(BaseModel):
    slot_id: int


class SlotIn(BaseModel):
    start_at: datetime
    end_at: datetime | None = None
    interviewer: str = Field(default="HR Team", max_length=255)

    @model_validator(mode="after")
    def _end_after_start(self):
        if self.end_at is not None and self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class SlotOut(BaseModel):
    id: int
    start_at: datetime
    end_at: datetime
    interviewer: str
    booked_application_id: int | None = None


def _slot_out(slot: InterviewSlot) -> SlotOut:
    return SlotOut(id=slot.id, start_at=slot.start_at, end_at=slot.end_at, interviewer=slot.interviewer,
                   booked_application_id=slot.booked_application_id)


@router.get("/slots", response_model=list[SlotOut])
def free_slots(user: Annotated[User, Depends(require_role("candidate", "employee", "hr", "admin"))],
               db: Annotated[Session, Depends(get_db)]):
    """Upcoming unbooked slots. Past slots are never listed (see app.scheduling.slots.list_free_slots)."""
    return [_slot_out(slot) for slot in list_free_slots(db)]


@router.post("/slots", response_model=SlotOut, status_code=201)
def create_slot(body: SlotIn, user: Annotated[User, Depends(require_role("hr", "admin"))],
                db: Annotated[Session, Depends(get_db)]):
    """HR opens a new interview slot (the seed creates two weeks of them; this adds one by hand)."""
    start = as_utc(body.start_at)
    if start <= datetime.now(timezone.utc):
        raise HTTPException(422, "The slot must start in the future")
    end = as_utc(body.end_at) if body.end_at else start + timedelta(hours=1)
    slot = InterviewSlot(start_at=start, end_at=end, interviewer=body.interviewer.strip() or "HR Team")
    db.add(slot)
    db.flush()
    log_event(db, action="slot_created", entity="slot", entity_id=slot.id, actor=user,
              details={"start_at": start.isoformat()}, commit=False)
    db.commit()
    db.refresh(slot)
    return _slot_out(slot)


@router.get("/slots/all", response_model=list[SlotOut])
def all_slots(user: Annotated[User, Depends(require_role("hr", "admin"))],
              db: Annotated[Session, Depends(get_db)], limit: int = 200):
    """Every slot with its booking, newest first: the HR view of the interview calendar."""
    rows = db.scalars(select(InterviewSlot).order_by(InterviewSlot.start_at.desc()).limit(max(1, min(limit, 500)))).all()
    return [_slot_out(slot) for slot in rows]


@router.post("/applications/{application_id}/book")
def book_application(application_id: int, body: BookIn,
                     user: Annotated[User, Depends(require_role("candidate"))],
                     db: Annotated[Session, Depends(get_db)]):
    application = db.get(Application, application_id)
    if application is None or application.candidate_id != user.id:
        raise HTTPException(404, "Application not found")
    if application.status != "shortlisted":
        raise HTTPException(409, "Application must be shortlisted")
    try:
        slot = book_slot(db, application_id, body.slot_id, get_email_sender())
    except SlotUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"application_id": application_id, "slot_id": slot.id,
            "status": "interview", "start_at": slot.start_at, "end_at": slot.end_at}


@router.get("/applications/{application_id}/slot")
def booked_slot(application_id: int, app: Annotated[Application, Depends(get_accessible_application)],
                db: Annotated[Session, Depends(get_db)]):
    """The interview booked for this application (owner or HR), or null."""
    slot = db.scalar(select(InterviewSlot).where(InterviewSlot.booked_application_id == application_id))
    return {"application_id": application_id, "slot": _slot_out(slot) if slot else None}
