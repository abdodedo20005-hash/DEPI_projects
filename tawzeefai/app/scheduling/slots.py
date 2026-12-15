"""Atomic interview-slot booking.

Two rules are enforced here, not in the router, so every caller gets them:
  * a slot can never be booked twice (single UPDATE ... WHERE booked_application_id IS NULL);
  * a slot in the past is never offered and never bookable.
Datetimes come back naive from SQLite and aware from PostgreSQL, so they are compared through `as_utc`.
"""
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit import log_event
from app.models import Application, InterviewSlot, StatusHistory, User
from app.scheduling.email import EmailSender
from app.status import can_transition


class SlotUnavailable(Exception):
    pass


def as_utc(value: datetime) -> datetime:
    """Treat a naive datetime as UTC (SQLite drops the offset) so comparisons never mix naive and aware values."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def list_free_slots(db: Session, after: datetime | None = None, limit: int = 50) -> list[InterviewSlot]:
    """Future, unbooked slots in start order. `after` defaults to now, so expired slots are never offered."""
    now = as_utc(after or datetime.now(timezone.utc))
    rows = db.scalars(select(InterviewSlot).where(InterviewSlot.booked_application_id.is_(None))
                      .order_by(InterviewSlot.start_at.asc())).all()
    free = [slot for slot in rows if as_utc(slot.start_at) >= now]
    return free[:limit]


def book_slot(db: Session, application_id: int, slot_id: int,
              email_sender: EmailSender | None = None) -> InterviewSlot:
    application = db.get(Application, application_id, with_for_update=True)
    slot = db.get(InterviewSlot, slot_id)
    if application is None or slot is None or slot.booked_application_id is not None:
        raise SlotUnavailable("slot is unavailable")
    if as_utc(slot.start_at) <= datetime.now(timezone.utc):
        raise SlotUnavailable("this interview slot is in the past")
    existing = db.scalar(select(InterviewSlot.id).where(
        InterviewSlot.booked_application_id == application_id).limit(1))
    if existing is not None:
        raise SlotUnavailable("application already has a slot")
    allowed, message = can_transition(application.status, "interview", "system")
    if not allowed:
        raise SlotUnavailable(message)

    result = db.execute(update(InterviewSlot).where(
        InterviewSlot.id == slot_id,
        InterviewSlot.booked_application_id.is_(None),
    ).values(booked_application_id=application_id))
    if result.rowcount != 1:
        db.rollback()
        raise SlotUnavailable("slot was taken")

    application.status = "interview"
    db.add(StatusHistory(application_id=application_id, status="interview",
                         actor_id=None, actor_role="system", note="interview slot booked"))
    user = db.get(User, application.candidate_id)
    if user is not None:
        log_event(db, action="interview_booked", entity="application", entity_id=application_id,
                  actor=user, details={"slot_id": slot_id}, commit=False)
    db.commit()
    db.refresh(slot)
    if email_sender is not None and user is not None:
        try:
            email_sender.send_booking(user.email, slot.start_at.isoformat(), slot.end_at.isoformat())
        except Exception:  # noqa: BLE001 - an email problem must never undo a booking
            log_event(db, action="interview_email_failed", entity="application",
                      entity_id=application_id, actor=user, details={"booking_preserved": True},
                      commit=True)
    return slot
