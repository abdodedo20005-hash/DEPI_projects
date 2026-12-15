import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.audit import log_event, redact
from app.models import AuditImmutableError, AuditLog
from tests.conftest import needs_postgres


def test_log_event_writes_row_and_redacts_pii(db):
    row = log_event(db, action="score_saved", entity="application", entity_id=7, actor_role="system",
                    details={"total": 71.5, "name": "Ahmed Mansour", "nested": {"email": "a@b.co", "ok": 1}})
    stored = db.get(AuditLog, row.id)
    assert stored.details["total"] == 71.5
    assert stored.details["name"] == "[REDACTED]" and stored.details["nested"]["email"] == "[REDACTED]"
    assert stored.details["nested"]["ok"] == 1


def test_redact_handles_lists():
    assert redact([{"phone": "010"}, {"x": 1}]) == [{"phone": "[REDACTED]"}, {"x": 1}]


def test_audit_rows_cannot_be_updated_or_deleted_via_orm(db):
    row = log_event(db, action="a", entity="e")
    row.action = "tampered"
    with pytest.raises(AuditImmutableError):
        db.commit()
    db.rollback()
    db.delete(db.get(AuditLog, row.id))
    with pytest.raises(AuditImmutableError):
        db.commit()
    db.rollback()


def test_login_events_are_audited(client, login):
    login("hr")
    client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": "wrong-password"})
    actions = [r["action"] for r in client.get("/hr/audit", headers=login("hr")).json()]
    assert "login" in actions and "login_failed" in actions


def test_failed_login_does_not_store_the_email(db, client):
    client.post("/auth/login", data={"username": "someone@example.com", "password": "wrong-password"})
    row = db.scalar(select(AuditLog).where(AuditLog.action == "login_failed"))
    assert "someone@example.com" not in str(row.details)


@needs_postgres
def test_postgres_trigger_blocks_raw_sql(db):
    log_event(db, action="a", entity="e")
    with pytest.raises(DBAPIError):
        db.execute(text("UPDATE audit_log SET action = 'x'"))
    db.rollback()
    with pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM audit_log"))
    db.rollback()
    with pytest.raises(DBAPIError):
        db.execute(text("TRUNCATE audit_log"))
    db.rollback()
