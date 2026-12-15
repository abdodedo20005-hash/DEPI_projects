"""Append-only audit logging (R13). Every screening decision and every denied access goes through log_event()."""
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog, User

# keys whose values must never be written to the log (PII / secrets)
PII_KEYS = {"name", "full_name", "email", "phone", "dob", "address", "governorate", "password",
            "hashed_password", "token", "raw_text", "national_id"}


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if k.lower() in PII_KEYS else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def log_event(db: Session, *, action: str, entity: str = "", entity_id: str | int | None = None,
              actor: User | None = None, actor_role: str | None = None, details: dict | None = None,
              commit: bool = True) -> AuditLog:
    row = AuditLog(
        actor_id=actor.id if actor else None,
        actor_role=actor_role or (actor.role if actor else "anonymous"),
        action=action, entity=entity, entity_id=None if entity_id is None else str(entity_id),
        details=redact(details or {}),
    )
    db.add(row)
    if commit:
        db.commit()
    return row
