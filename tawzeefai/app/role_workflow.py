"""Role assignment and final hiring, with one transaction per operation."""

from threading import Lock

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.models import Application, HireConfirmation, StatusHistory, User
from app.status import HR_ROLES, can_transition

_local_lock = Lock()


def _check_result(result: str, *, entity: str, invalid_message: str) -> None:
    if result == "forbidden":
        raise HTTPException(403, "Your role does not permit this action")
    if result == "missing":
        raise HTTPException(404, f"{entity} not found")
    if result == "invalid":
        raise HTTPException(409, invalid_message)
    if result not in ("changed", "unchanged"):
        raise RuntimeError(f"Unexpected {entity.lower()} workflow result")


def _lock_standalone_db(db: Session) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(4261208002)"))


def assign_role(db: Session, actor: User, account_id: int, role: str) -> None:
    if settings.use_supabase:
        result = db.execute(text("SELECT private.admin_change_role(:actor, :account, :role)"),
                            {"actor": actor.id, "account": account_id, "role": role}).scalar_one()
        _check_result(result, entity="User", invalid_message="Unknown application role")
        db.commit()
        return

    with _local_lock:
        _lock_standalone_db(db)
        db.refresh(actor)
        if not actor.is_active or actor.role != "admin":
            raise HTTPException(403, "Your role does not permit this action")
        account = db.get(User, account_id, with_for_update=True)
        if account is None:
            raise HTTPException(404, "User not found")
        if account.role != role:
            prior = account.role
            log_event(db, action="role_changed", entity="user", entity_id=account.id, actor=actor,
                      details={"previous_role": prior, "new_role": role}, commit=False)
            account.role = role
        db.commit()


def confirm_hire(db: Session, actor: User, application_id: int) -> None:
    if settings.use_supabase:
        result = db.execute(text("SELECT private.confirm_final_hire(:actor, :application)"),
                            {"actor": actor.id, "application": application_id}).scalar_one()
        _check_result(result, entity="Application", invalid_message="The application is not eligible for final hire")
        db.commit()
        return

    with _local_lock:
        _lock_standalone_db(db)
        db.refresh(actor)
        if not actor.is_active or actor.role not in HR_ROLES:
            raise HTTPException(403, "Your role does not permit this action")
        application = db.get(Application, application_id, with_for_update=True)
        if application is None:
            raise HTTPException(404, "Application not found")
        if db.get(HireConfirmation, application_id) is not None:
            db.commit()
            return
        account = db.get(User, application.candidate_id, with_for_update=True)
        allowed, _ = can_transition(application.status, "hired", actor.role)
        if not allowed or account is None or not account.is_active or account.role != "candidate":
            raise HTTPException(409, "The application is not eligible for final hire")
        application.status = "hired"
        account.role = "employee"
        db.add(HireConfirmation(application_id=application_id, actor_id=actor.id))
        db.add(StatusHistory(application_id=application_id, status="hired", actor_id=actor.id,
                             actor_role=actor.role, note="final hiring confirmed"))
        log_event(db, action="role_changed", entity="user", entity_id=account.id, actor=actor,
                  details={"previous_role": "candidate", "new_role": "employee",
                           "application_id": application_id}, commit=False)
        db.commit()
