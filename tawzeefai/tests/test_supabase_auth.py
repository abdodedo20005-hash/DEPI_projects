from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import supabase_auth
from app.config import settings
from app.models import CV, User
from app.routers import cvs


@pytest.fixture
def signed_token(monkeypatch):
    monkeypatch.setattr(settings, "supabase_url", "https://auth.test.example")
    monkeypatch.setattr(settings, "supabase_publishable_key", "public-test-key")
    signing_key = ec.generate_private_key(ec.SECP256R1())
    verify_key = SimpleNamespace(key=signing_key.public_key(), algorithm_name="ES256")
    jwks = SimpleNamespace(get_signing_key_from_jwt=lambda _: verify_key)
    monkeypatch.setattr(supabase_auth, "_jwks", lambda _: jwks)

    def sign(subject, **claims):
        payload = {
            "sub": str(subject), "iss": supabase_auth.auth_url(), "aud": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5), "role": "authenticated",
            **claims,
        }
        return jwt.encode(payload, signing_key, algorithm="ES256", headers={"kid": "test-key"})

    return sign


def test_supabase_profile_uses_database_role_and_active_state(db, client, signed_token):
    subject = uuid4()
    user = User(email="supabase-user@test.example", role="candidate", auth_uid=subject, full_name="Candidate")
    db.add(user)
    db.commit()
    headers = {"Authorization": f"Bearer {signed_token(subject, app_metadata={'tawzeef_role': 'admin'})}"}

    assert client.get("/auth/me", headers=headers).json()["role"] == "candidate"
    assert client.get("/hr/ping", headers=headers).status_code == 403
    user.is_active = False
    db.add(user)
    db.commit()
    assert client.get("/auth/me", headers=headers).status_code == 401


@pytest.mark.parametrize("claims", [
    {"iss": "https://elsewhere.test.example/auth/v1"},
    {"aud": "anon"},
    {"exp": 1},
    {"role": "service_role"},
])
def test_invalid_supabase_claims_are_refused(client, signed_token, claims):
    token = signed_token(uuid4(), **claims)
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_supabase_browser_config_exposes_only_public_settings(client, signed_token):
    config = client.get("/auth/config")
    assert config.json() == {
        "provider": "supabase", "url": "https://auth.test.example", "publishable_key": "public-test-key",
    }
    assert config.headers["cache-control"] == "no-store"
    assert client.post("/auth/login", data={"username": "user@test.example", "password": "unused"}).status_code == 410


def test_private_cv_details_and_delete_follow_application_roles(db, signed_token, monkeypatch):
    profiles = {}
    for name, role in (("owner", "candidate"), ("other", "candidate"), ("hr", "hr"), ("employee", "employee")):
        profile = User(email=f"{name}@cv.test.example", auth_uid=uuid4(), role=role)
        profiles[name] = profile
        db.add(profile)
    db.flush()
    cv_id = uuid4()
    db.add(CV(id=cv_id, candidate_id=profiles["owner"].id, file_name="cv.pdf",
              storage_path=f"{profiles['owner'].auth_uid}/{cv_id}/cv.pdf", file_type="application/pdf",
              file_hash="a" * 64, file_size=100, status="ready"))
    db.commit()
    web = FastAPI()
    web.include_router(cvs.router)
    client = TestClient(web)
    remote_events = []
    monkeypatch.setattr(cvs, "signed_download", lambda _: "https://storage.test.example/download")
    monkeypatch.setattr(cvs, "delete_cv_object", lambda record: remote_events.append(record.id))

    def bearer(name):
        return {"Authorization": f"Bearer {signed_token(profiles[name].auth_uid)}"}

    own_path = f"/candidate/cvs/{cv_id}"
    hr_path = f"/hr/cvs/{cv_id}"
    assert client.get(own_path, headers=bearer("owner")).json()["expires_in"] == 120
    assert client.get(own_path, headers=bearer("other")).status_code == 404
    assert client.get(hr_path, headers=bearer("employee")).status_code == 403
    assert client.get(hr_path, headers=bearer("hr")).status_code == 200
    assert client.delete(f"/admin/cvs/{cv_id}", headers=bearer("owner")).status_code == 403
    assert client.delete(own_path, headers=bearer("owner")).status_code == 204
    assert remote_events == [cv_id]
    assert client.get(own_path, headers=bearer("owner")).status_code == 404
