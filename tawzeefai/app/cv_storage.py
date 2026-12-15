"""Private CV object operations and their database inventory."""

import hashlib
from pathlib import PurePosixPath
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.models import CV, User
from app.supabase_auth import service_headers

FILE_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
SIGNED_URL_SECONDS = 120


def _storage_url() -> str:
    return settings.supabase_url.rstrip("/") + "/storage/v1"


def _request(method: str, path: str, *, headers=None, **kwargs) -> httpx.Response:
    try:
        response = httpx.request(method, _storage_url() + path, timeout=20,
                                 headers={**service_headers(), **(headers or {})}, **kwargs)
    except httpx.RequestError as exc:
        raise HTTPException(503, "CV storage is unavailable") from exc
    if not response.is_success:
        raise HTTPException(502, "Supabase Storage could not complete the CV operation")
    return response


def save_cv(db: Session, user: User, filename: str, content: bytes, kind: str, *,
            application_id: int | None = None) -> CV:
    if user.auth_uid is None:
        raise HTTPException(403, "A Supabase identity is required to store a CV")
    cv_id = uuid4()
    name = PurePosixPath(filename.replace("\\", "/")).name[:255] or f"cv.{kind}"
    cv = CV(
        id=cv_id, candidate_id=user.id, application_id=application_id, file_name=name,
        storage_path=f"{user.auth_uid}/{cv_id}/cv.{kind}", file_type=FILE_TYPES[kind],
        file_size=len(content), file_hash=hashlib.sha256(content).hexdigest(), status="uploading",
    )
    # Persist a recovery record before contacting Storage. An incomplete upload is never visible to users.
    db.add(cv)
    db.commit()
    _request("POST", f"/object/cvs/{quote(cv.storage_path)}",
             headers={"Content-Type": cv.file_type}, content=content)
    cv.status = "ready"
    db.commit()
    return cv


def signed_download(cv: CV) -> str:
    response = _request("POST", f"/object/sign/cvs/{quote(cv.storage_path)}",
                        json={"expiresIn": SIGNED_URL_SECONDS})
    path = response.json().get("signedURL", "")
    if not path.startswith("/object/sign/cvs/"):
        raise HTTPException(502, "Supabase Storage returned an invalid signed URL")
    return _storage_url() + path


def delete_cv_object(cv: CV) -> None:
    _request("DELETE", "/object/cvs", json={"prefixes": [cv.storage_path]})
