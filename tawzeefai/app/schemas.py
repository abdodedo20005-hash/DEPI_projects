"""API request/response models (distinct from app/contracts.py, which is the module-to-module contract)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    role: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class RegisterIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=255)


class UserCreate(RegisterIn):
    role: str = Field(pattern="^(candidate|employee|hr|admin)$")


class RoleChange(BaseModel):
    role: Literal["candidate", "employee", "hr", "admin"]


class ApplicationCreate(BaseModel):
    job_id: str


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    candidate_id: int
    job_id: str
    status: str
    hr_decision: str | None = None
    cv_filename: str | None = None
    created_at: datetime
    updated_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_id: int | None
    actor_role: str
    action: str
    entity: str
    entity_id: str | None
    details: dict
    created_at: datetime
