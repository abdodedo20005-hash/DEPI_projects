import hashlib
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.db import get_db
from app.models import User
from app.ratelimit import limiter
from app.schemas import RegisterIn, TokenOut, UserOut
from app.security import CurrentUser, create_access_token, hash_password, verify_password
from app.status import Role

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_key(email: str, request: Request) -> str:
    """The throttle key: the email plus the client address.

    The socket address is the truth unless TRUSTED_PROXY is on, because X-Forwarded-For is written by the caller and a
    rotating value would give every attempt its own counter.
    """
    ip = request.client.host if request.client else "unknown"
    if settings.trusted_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            ip = forwarded.split(",")[0].strip() or ip
    return f"{email}|{ip}"


def _throttling_enabled() -> bool:
    return settings.app_env != "test"


@router.get("/config")
def browser_config(response: Response):
    response.headers["Cache-Control"] = "no-store"
    if settings.use_supabase:
        return {"provider": "supabase", "url": settings.supabase_url,
                "publishable_key": settings.supabase_publishable_key}
    return {"provider": "local"}


@router.post("/login", response_model=TokenOut)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request,
          db: Annotated[Session, Depends(get_db)]):
    if settings.use_supabase:
        raise HTTPException(410, "Sign in with Supabase Auth")
    email = form.username.strip().lower()
    key = _client_key(email, request)
    if _throttling_enabled():
        wait = limiter.retry_after(key)
        if wait:
            log_event(db, action="login_throttled", entity="auth",
                      details={"email_sha256": hashlib.sha256(email.encode()).hexdigest()[:16], "retry_after": wait})
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                f"Too many failed attempts. Try again in {wait} seconds.",
                                headers={"Retry-After": str(wait)})
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active or not verify_password(form.password, user.hashed_password):
        if _throttling_enabled():
            limiter.fail(key)
        log_event(db, action="login_failed", entity="auth",
                  details={"email_sha256": hashlib.sha256(email.encode()).hexdigest()[:16]})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    if _throttling_enabled():
        limiter.reset(key)
    log_event(db, action="login", entity="auth", actor=user)
    return TokenOut(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.post("/register", response_model=UserOut, status_code=201)
def register(body: RegisterIn, db: Annotated[Session, Depends(get_db)]):
    """Self-registration always creates a *candidate*. Other roles are created by an admin."""
    if settings.use_supabase:
        raise HTTPException(410, "Register with Supabase Auth")
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(email=email, full_name=body.full_name, role=Role.candidate.value,
                hashed_password=hash_password(body.password))
    db.add(user)
    db.commit()
    log_event(db, action="user_registered", entity="user", entity_id=user.id, actor=user)
    return user


@router.get("/me", response_model=UserOut)
@router.get("/profile", response_model=UserOut)
def me(user: CurrentUser):
    return user
