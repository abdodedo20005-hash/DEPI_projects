from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.audit import log_event
from app.contracts import answer_policy
from app.db import get_db
from app.models import User
from app.rag.answer import answer_job_question
from app.rag.index import chunk_count, index_all
from app.security import require_role

router = APIRouter(tags=["rag"])


class AskIn(BaseModel):
    question: str
    job_id: str | None = None


@router.post("/policy/ask")
def ask_policy(body: AskIn, user: Annotated[User, Depends(require_role("employee", "hr", "admin"))]):
    return answer_policy(body.question).model_dump(mode="json")


@router.post("/jobs/ask")
def ask_job(body: AskIn, user: Annotated[User, Depends(require_role("candidate", "employee", "hr", "admin"))]):
    answer = answer_policy(body.question, body.job_id) if body.job_id else answer_job_question(body.question)
    return answer.model_dump(mode="json")


@router.post("/admin/rag/reindex")
def reindex(user: Annotated[User, Depends(require_role("admin"))], db: Annotated[Session, Depends(get_db)]):
    """Rebuild the search index (handbook PDF, job descriptions, hire patterns)."""
    counts = index_all(db)
    log_event(db, action="rag_reindexed", entity="chunks", actor=user, details=counts)
    return {"indexed": counts}


@router.get("/rag/status")
def rag_status(user: Annotated[User, Depends(require_role("hr", "admin"))], db: Annotated[Session, Depends(get_db)]):
    return {"chunks": chunk_count(db)}
