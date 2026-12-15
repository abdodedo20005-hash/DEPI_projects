import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.db import get_db
from app.models import User
from app.rag.index import chunk_count
from app.role_workflow import assign_role
from app.schemas import RoleChange, UserCreate, UserOut
from app.security import hash_password, require_role
from app.supabase_auth import create_staff_identity

router = APIRouter(prefix="/admin", tags=["admin"])
Admin = Annotated[User, Depends(require_role("admin"))]
RESULTS_DIR = Path(__file__).resolve().parents[2] / "evaluation" / "results"


@router.get("/ping")
def ping(user: Admin):
    return {"ok": True, "role": user.role}


@router.get("/users", response_model=list[UserOut])
def list_users(user: Admin, db: Annotated[Session, Depends(get_db)]):
    return db.scalars(select(User).order_by(User.id)).all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, admin: Admin, db: Annotated[Session, Depends(get_db)]):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Email already registered")
    if settings.use_supabase:
        # Supabase creates the identity and its profile in the same transaction.
        subject = create_staff_identity(email, body.password, body.full_name, body.role)
        user = db.scalar(select(User).where(User.auth_uid == subject))
        if user is None or user.role != body.role:
            raise HTTPException(502, "The Supabase identity has an incomplete TawzeefAI profile")
    else:
        user = User(email=email, full_name=body.full_name, role=body.role,
                    hashed_password=hash_password(body.password))
        db.add(user)
        db.commit()
    log_event(db, action="user_created_by_admin", entity="user", entity_id=user.id, actor=admin,
              details={"role": body.role})
    return user


@router.patch("/users/{user_id}/role", response_model=UserOut)
def change_user_role(user_id: int, body: RoleChange, admin: Admin, db: Annotated[Session, Depends(get_db)]):
    assign_role(db, admin, user_id, body.role)
    return db.get(User, user_id, populate_existing=True)


@router.get("/evaluations")
def evaluations(user: Annotated[User, Depends(require_role("hr", "admin"))]):
    """The evaluation results committed under evaluation/results/, summarised for the UI (no recomputation)."""
    if not RESULTS_DIR.is_dir():
        return {"files": [], "summary": {}}
    files = []
    for path in sorted(RESULTS_DIR.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            files.append({"name": path.name, "error": "unreadable"})
            continue
        entry = {"name": path.name, "kind": path.stem.split("_")[0], "modified": path.stat().st_mtime}
        if isinstance(payload, dict) and "results" in payload:
            entry["meta"] = payload.get("meta", {})
            entry["table"] = payload["results"]
            if isinstance(payload.get("summary"), dict):  # e.g. cost_latency_*.json: totals above the per-CV rows
                entry["summary"] = payload["summary"]
        elif isinstance(payload, dict) and "summary" in payload:
            entry["summary"] = payload["summary"]
        elif isinstance(payload, list):
            entry["rows"] = len(payload)
            entry["passed"] = sum(1 for row in payload if isinstance(row, dict) and row.get("passed"))
        elif isinstance(payload, dict) and "worst" in payload:
            entry["worst"] = payload["worst"]
        files.append(entry)
    latest: dict[str, dict] = {}
    for entry in files:
        kind = entry.get("kind")
        if kind and (kind not in latest or entry.get("modified", 0) > latest[kind].get("modified", 0)):
            latest[kind] = entry
    return {"files": files, "latest": latest, "chunks": None}


@router.get("/rag/status")
def rag_status(user: Annotated[User, Depends(require_role("hr", "admin"))], db: Annotated[Session, Depends(get_db)]):
    return {"chunks": chunk_count(db)}
