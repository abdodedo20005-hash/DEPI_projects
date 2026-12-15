"""Idempotent seed data: demo users, the 18 jobs from data/jobs, and two weeks of interview slots.

Run: python -m app.seed      (the demo password comes from SEED_PASSWORD in .env: demo/dev only!)
"""
import json
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal, init_db
from app.models import InterviewSlot, Job, User
from app.security import hash_password

ROOT = Path(__file__).resolve().parent.parent
DEMO_USERS = [
    ("candidate1@tawzeef.example.com", "Candidate One", "candidate"),
    ("candidate2@tawzeef.example.com", "Candidate Two", "candidate"),
    ("employee@tawzeef.example.com", "Demo Employee", "employee"),
    ("hr@tawzeef.example.com", "Demo HR", "hr"),
    ("admin@tawzeef.example.com", "Demo Admin", "admin"),
]


def seed_users(db: Session) -> int:
    n = 0
    pw_hash = hash_password(settings.seed_password)
    for email, name, role in DEMO_USERS:
        if not db.scalar(select(User).where(User.email == email)):
            db.add(User(email=email, full_name=name, role=role, hashed_password=pw_hash))
            n += 1
    db.commit()
    return n


def seed_jobs(db: Session) -> int:
    n = 0
    for path in sorted((ROOT / "data/jobs").glob("*.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        job = db.get(Job, spec["job_id"])
        if job is None:
            db.add(Job(job_id=spec["job_id"], title=spec["title"], title_ar=spec.get("title_ar", ""),
                       tier=spec.get("tier", "core"), spec=spec))
            n += 1
        else:
            job.spec, job.title, job.tier = spec, spec["title"], spec.get("tier", "core")
    db.commit()
    return n


def seed_slots(db: Session, days: int = 14) -> int:
    if db.scalar(select(InterviewSlot).limit(1)):
        return 0
    n, today = 0, datetime.now(timezone.utc).date()
    for d in range(1, days + 1):
        day = today + timedelta(days=d)
        if day.weekday() in (4, 5):  # Friday, Saturday are the weekend
            continue
        for hour in (10, 11, 12, 13, 14, 15):
            start = datetime.combine(day, time(hour), tzinfo=timezone.utc)
            db.add(InterviewSlot(start_at=start, end_at=start + timedelta(hours=1)))
            n += 1
    db.commit()
    return n


def seed_rag(db: Session) -> dict:
    from app.rag.index import index_all

    return index_all(db)


def seed_all() -> dict:
    if settings.use_supabase:
        raise RuntimeError("The demo seed command is only available with the local authentication provider")
    init_db()
    with SessionLocal() as db:
        result = {"users": seed_users(db), "jobs": seed_jobs(db), "slots": seed_slots(db)}
        result["rag_chunks"] = seed_rag(db)
        return result


if __name__ == "__main__":
    print("seeded:", seed_all())
    print(f"demo password for all demo users: {settings.seed_password!r} (change SEED_PASSWORD for anything shared)")
