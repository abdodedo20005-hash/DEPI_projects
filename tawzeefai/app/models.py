"""Database tables. One place, shared by every module; change only through a reviewed PR."""
from datetime import datetime, timezone
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer, SmallInteger, String, Text,
                        UniqueConstraint, Uuid, event)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from app.config import settings

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class EmbeddingType(TypeDecorator):
    """pgvector column on PostgreSQL, JSON list on SQLite (so unit tests run without a server)."""
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(settings.embedding_dim))
        return dialect.type_descriptor(JSON())


class AuditImmutableError(RuntimeError):
    pass


class Base(DeclarativeBase):
    pass


class ApplicationRole(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(SmallInteger().with_variant(Integer(), "sqlite"), primary_key=True)
    name: Mapped[str] = mapped_column(String(20), unique=True)
    description: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(255), default="")
    role: Mapped[str] = mapped_column(String(20))
    role_id: Mapped[int | None] = mapped_column(ForeignKey("roles.id"))
    # The managed auth.users foreign key is installed by the Supabase migration.
    auth_uid: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class CV(Base):
    __tablename__ = "cvs"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"), index=True)
    file_name: Mapped[str] = mapped_column(String(255))
    storage_path: Mapped[str] = mapped_column(String(500), unique=True)
    file_type: Mapped[str] = mapped_column(String(100))
    file_size: Mapped[int] = mapped_column(Integer)
    file_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    title_ar: Mapped[str] = mapped_column(String(255), default="")
    tier: Mapped[str] = mapped_column(String(16), default="core")
    version: Mapped[int] = mapped_column(Integer, default=1)
    spec: Mapped[dict] = mapped_column(JSONType)  # the full job JSON from data/jobs
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("candidate_id", "job_id", name="uq_candidate_job"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.job_id"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="applied", index=True)
    cv_filename: Mapped[str | None] = mapped_column(String(255))
    cv_sha256: Mapped[str | None] = mapped_column(String(64), index=True)  # duplicate-CV detection
    cv_path: Mapped[str | None] = mapped_column(String(500))
    hr_decision: Mapped[str | None] = mapped_column(String(16))  # approved | rejected
    hr_decision_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    hr_decision_reason: Mapped[str | None] = mapped_column(Text)
    hr_decision_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class HireConfirmation(Base):
    __tablename__ = "hire_confirmations"
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), primary_key=True)
    parse_status: Mapped[str] = mapped_column(String(24), default="pending")
    parsed_json: Mapped[dict | None] = mapped_column(JSONType)  # original data incl. PII: HR-only
    masked_json: Mapped[dict | None] = mapped_column(JSONType)  # the only thing the scorer may see
    flags: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Score(Base):
    __tablename__ = "scores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    total: Mapped[float] = mapped_column(Float)
    breakdown: Mapped[dict] = mapped_column(JSONType)
    evidence: Mapped[list] = mapped_column(JSONType)
    flags: Mapped[list] = mapped_column(JSONType, default=list)
    config_version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StatusHistory(Base):
    __tablename__ = "status_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    status: Mapped[str] = mapped_column(String(24))
    actor_id: Mapped[int | None] = mapped_column(Integer)
    actor_role: Mapped[str] = mapped_column(String(20), default="system")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)  # time-to-hire comes from here


class AuditLog(Base):
    """Append-only (R13): blocked at ORM level here and by a trigger on PostgreSQL (see db.init_db)."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(Integer)  # no FK on purpose: the log must outlive users
    actor_role: Mapped[str] = mapped_column(String(20), default="anonymous")
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity: Mapped[str] = mapped_column(String(64), default="")
    entity_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


@event.listens_for(AuditLog, "before_update")
def _audit_no_update(*_):
    raise AuditImmutableError("audit_log rows cannot be updated")


@event.listens_for(AuditLog, "before_delete")
def _audit_no_delete(*_):
    raise AuditImmutableError("audit_log rows cannot be deleted")


class InterviewSlot(Base):
    __tablename__ = "interview_slots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    interviewer: Mapped[str] = mapped_column(String(255), default="HR Team")
    # unique => one application can hold one slot; booking must be an atomic
    # UPDATE ... WHERE booked_application_id IS NULL so two people can never take the same slot
    booked_application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"), unique=True)


class Chunk(Base):
    """RAG chunks for all three collections (doc_type = handbook | job_description | hire_pattern)."""
    __tablename__ = "chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_type: Mapped[str] = mapped_column(String(32), index=True)
    doc_name: Mapped[str] = mapped_column(String(255))
    page: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(255))
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.job_id"), index=True)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list | None] = mapped_column(EmbeddingType)
