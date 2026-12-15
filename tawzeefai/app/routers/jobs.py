from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Job
from app.security import CurrentUser

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobOut(BaseModel):
    job_id: str
    title: str
    title_ar: str
    tier: str


@router.get("", response_model=list[JobOut])
def list_jobs(user: CurrentUser, db: Annotated[Session, Depends(get_db)]):
    return [JobOut(job_id=j.job_id, title=j.title, title_ar=j.title_ar, tier=j.tier)
            for j in db.scalars(select(Job).order_by(Job.title)).all()]
