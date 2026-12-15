"""Passwords, JWT, role checks (RBAC) and object-level access checks (anti-IDOR)."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log_event
from app.config import settings
from app.db import get_db
from app.models import Application, User
from app.status import HR_ROLES, Role
from app.supabase_auth import access_token_subject

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=settings.bcrypt_rounds)).decode()


def verify_password(password: str, hashed: str | None) -> bool:
    if hashed is None:
        return False
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def create_access_token(user: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    return jwt.encode({"sub": str(user.id), "role": user.role, "exp": exp}, settings.jwt_secret,
                      algorithm=settings.jwt_algorithm)


def get_current_user(token: Annotated[str | None, Depends(oauth2_scheme)],
                     db: Annotated[Session, Depends(get_db)]) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated",
                                 headers={"WWW-Authenticate": "Bearer"})
    if not token:
        raise unauthorized
    try:
        if settings.use_supabase:
            subject = access_token_subject(token)
            user = db.scalar(select(User).where(User.auth_uid == subject))
        else:
            payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
            user = db.get(User, int(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized from None
    if user is None or not user.is_active:
        raise unauthorized
    return user  # the role always comes from the database, never from the token


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: str):
    """Dependency factory: `user = Depends(require_role("hr", "admin"))`. Denied attempts are audited."""
    allowed = {r.value if isinstance(r, Role) else r for r in roles}

    def checker(request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> User:
        if user.role not in allowed:
            log_event(db, action="access_denied", entity=request.url.path, actor=user,
                      details={"method": request.method, "required": sorted(allowed)})
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this resource")
        return user

    return checker


def get_accessible_application(application_id: int, request: Request, user: CurrentUser,
                               db: Annotated[Session, Depends(get_db)]) -> Application:
    """Object-level check: HR/admin see any application, a candidate only their own."""
    app = db.get(Application, application_id)
    if user.role in HR_ROLES:
        if app is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found")
        return app
    if user.role == Role.candidate.value:
        if app is None or app.candidate_id != user.id:
            if app is not None:  # exists but belongs to someone else: log it, answer 404 (do not reveal it exists)
                log_event(db, action="access_denied", entity=f"application:{application_id}", actor=user,
                          details={"reason": "not_owner", "path": request.url.path})
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found")
        return app
    log_event(db, action="access_denied", entity=f"application:{application_id}", actor=user,
              details={"reason": "role_not_allowed"})
    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this resource")
