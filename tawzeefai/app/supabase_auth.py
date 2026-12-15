"""Verify Supabase identities and create staff identities through the Admin API."""

from functools import lru_cache
from uuid import UUID

import httpx
import jwt
from fastapi import HTTPException

from app.config import settings

TIMEOUT = 8.0


def auth_url() -> str:
    return settings.supabase_url.rstrip("/") + "/auth/v1"


@lru_cache(maxsize=4)
def _jwks(issuer: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(issuer + "/.well-known/jwks.json", timeout=TIMEOUT, lifespan=300)


def access_token_subject(token: str) -> UUID:
    issuer = auth_url()
    header = jwt.get_unverified_header(token)
    algorithm = header.get("alg")
    required = {"require": ["aud", "exp", "iss", "sub"]}
    if algorithm == "HS256":
        # Legacy symmetric projects are verified by the issuing Auth server.
        try:
            response = httpx.get(
                issuer + "/user", timeout=TIMEOUT,
                headers={"apikey": settings.supabase_publishable_key, "Authorization": f"Bearer {token}"},
            )
        except httpx.RequestError as exc:
            raise HTTPException(503, "Supabase Auth is unavailable") from exc
        if response.status_code in (401, 403):
            raise jwt.InvalidTokenError("Supabase rejected the access token")
        if not response.is_success:
            raise HTTPException(503, "Supabase Auth is unavailable")
        claims = jwt.decode(
            token, options={**required, "verify_signature": False, "verify_exp": True,
                            "verify_iss": True, "verify_aud": True},
            issuer=issuer, audience="authenticated",
        )
        identity = response.json()
        if identity.get("id") != claims["sub"] or not identity.get("email_confirmed_at"):
            raise jwt.InvalidTokenError("The signed-in email identity is unavailable")
    elif algorithm in ("ES256", "RS256"):
        try:
            key = _jwks(issuer).get_signing_key_from_jwt(token)
        except jwt.PyJWKClientConnectionError as exc:
            raise HTTPException(503, "Supabase Auth is unavailable") from exc
        if key.algorithm_name != algorithm:
            raise jwt.InvalidTokenError("JWT algorithm does not match the signing key")
        claims = jwt.decode(token, key=key.key, algorithms=[algorithm], options=required,
                            issuer=issuer, audience="authenticated")
    else:
        raise jwt.InvalidTokenError("Unexpected Supabase JWT algorithm")

    if claims.get("role") != "authenticated":
        raise jwt.InvalidTokenError("Expected a user access token")
    return UUID(claims["sub"])


def service_headers() -> dict[str, str]:
    secret = settings.supabase_service_role_key.get_secret_value()
    headers = {"apikey": secret}
    if not secret.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {secret}"
    return headers


def create_staff_identity(email: str, password: str, full_name: str, role: str) -> UUID:
    try:
        response = httpx.post(
            auth_url() + "/admin/users", headers=service_headers(), timeout=TIMEOUT,
            json={
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {"full_name": full_name},
                "app_metadata": {"tawzeef_role": role},
            },
        )
    except httpx.RequestError as exc:
        raise HTTPException(503, "Supabase Auth is unavailable") from exc
    if not response.is_success:
        if response.status_code in (400, 409, 422):
            payload = response.json()
            if payload.get("error_code", payload.get("code")) in {"email_exists", "user_already_exists"}:
                raise HTTPException(409, "Email already registered")
            raise HTTPException(422, "Supabase could not create the account with those details")
        raise HTTPException(502, "Supabase could not create the account")
    return UUID(response.json()["id"])
