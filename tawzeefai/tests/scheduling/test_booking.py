"""Executable spec for OWNER D (app/scheduling/slots.py): a slot can never be double-booked."""
import pytest

from app.models import Application, User
from app.scheduling.slots import SlotUnavailable, book_slot, list_free_slots
from app.scheduling.email import ConsoleEmailSender, EmailSender, GmailEmailSender
import app.scheduling.email as email_module
from sqlalchemy import select

def _two_applications(db):
    users = db.scalars(select(User).where(User.role == "candidate").order_by(User.id)).all()
    apps = [Application(candidate_id=u.id, job_id="data_analyst", status="shortlisted") for u in users[:2]]
    db.add_all(apps)
    db.commit()
    return apps


def test_second_booking_of_the_same_slot_fails(db):
    a, b = _two_applications(db)
    slot = list_free_slots(db)[0]
    assert book_slot(db, a.id, slot.id).booked_application_id == a.id
    with pytest.raises(SlotUnavailable):
        book_slot(db, b.id, slot.id)


def test_one_application_cannot_hold_two_slots(db):
    a, _ = _two_applications(db)
    s1, s2 = list_free_slots(db)[:2]
    book_slot(db, a.id, s1.id)
    with pytest.raises(SlotUnavailable):
        book_slot(db, a.id, s2.id)


def test_booked_slot_leaves_the_free_list(db):
    a, _ = _two_applications(db)
    slot = list_free_slots(db)[0]
    book_slot(db, a.id, slot.id)
    assert slot.id not in {s.id for s in list_free_slots(db)}


def test_booking_api_owner_status_and_slots(client, login, db):
    candidate = login("candidate1")
    result = client.post("/applications", json={"job_id": "data_analyst"}, headers=candidate)
    application_id = result.json()["id"]
    application = db.get(Application, application_id)
    application.status = "shortlisted"
    db.commit()

    slots = client.get("/slots", headers=candidate)
    assert slots.status_code == 200 and slots.json()
    slot_id = slots.json()[0]["id"]
    booked = client.post(f"/applications/{application_id}/book",
                         json={"slot_id": slot_id}, headers=candidate)
    assert booked.status_code == 200
    assert client.get(f"/applications/{application_id}/status", headers=candidate).json()["status"] == "interview"

    other = login("candidate2")
    assert client.post(f"/applications/{application_id}/book",
                       json={"slot_id": slot_id}, headers=other).status_code == 404


def test_email_failure_does_not_undo_booking(db):
    application, _ = _two_applications(db)
    slot = list_free_slots(db)[0]

    class FailingEmail(EmailSender):
        def send_booking(self, recipient, start_at, end_at):
            raise RuntimeError("email unavailable")

    booked = book_slot(db, application.id, slot.id, FailingEmail())
    assert booked.booked_application_id == application.id


def test_gmail_sender_uses_smtp(monkeypatch):
    monkeypatch.setattr(email_module.settings, "gmail_user", "test@example.com")
    monkeypatch.setattr(email_module.settings, "gmail_app_password", "test-password")
    calls = {}

    class SMTP:
        def __init__(self, *args, **kwargs):
            calls["host"] = args
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def starttls(self):
            calls["starttls"] = True
        def login(self, user, password):
            calls["login"] = (user, password)
        def send_message(self, message):
            calls["recipient"] = message["To"]

    monkeypatch.setattr(email_module.smtplib, "SMTP", SMTP)
    GmailEmailSender().send_booking("candidate@example.com", "2026-12-01T10:00", "2026-12-01T11:00")
    assert calls["starttls"] and calls["recipient"] == "candidate@example.com"
