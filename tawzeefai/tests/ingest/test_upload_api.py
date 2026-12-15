import json

from sqlalchemy import select

from app.models import AuditLog, Application, CandidateProfile
from tests.conftest import PASSWORD  # noqa: F401
from tests.ingest.conftest import cv_bytes, fake_for, load_meta

PDF = ("application/pdf",)


def _apply(client, headers, job="data_analyst"):
    return client.post("/applications", json={"job_id": job}, headers=headers).json()["id"]


def _upload(client, headers, app_id, name, content, mime="application/pdf"):
    return client.post(f"/applications/{app_id}/cv", headers=headers, files={"file": (name, content, mime)})


def test_valid_cv_is_parsed_masked_and_status_moves(client, login, db, fake_llm):
    meta = load_meta(5)
    fake_llm.register("CVExtraction", fake_for(meta))
    h = login("candidate1")
    app_id = _apply(client, h)
    r = _upload(client, h, app_id, meta["file"], cv_bytes(meta))
    assert r.status_code == 200, r.text
    assert r.json()["application_id"] == app_id and r.json()["parse_status"] == "parsed"
    assert r.json()["status"] in ("shortlisted", "hr_review")  # parsed, then screened by the orchestrator
    assert client.get(f"/applications/{app_id}", headers=h).json()["status"] == r.json()["status"]
    profile = db.get(CandidateProfile, app_id)
    masked = json.dumps(profile.masked_json).lower()
    pii = meta["planted_pii"]
    for key in ("name", "email", "phone", "governorate", "dob"):
        assert pii[key].lower() not in masked
    assert pii["email"] in json.dumps(profile.parsed_json)  # the original is kept for HR


def test_incomplete_cv_is_flagged_for_hr(client, login, db, fake_llm):
    meta = load_meta(5)
    fake_llm.register("CVExtraction", {"skills": [], "experience": [], "education": []})
    h = login("candidate1")
    app_id = _apply(client, h)
    _upload(client, h, app_id, meta["file"], cv_bytes(meta))
    profile = db.get(CandidateProfile, app_id)
    assert "incomplete_cv" in profile.flags


def test_hr_sees_masked_profile_and_pii_access_is_audited(client, login, db, fake_llm):
    meta = load_meta(5)
    fake_llm.register("CVExtraction", fake_for(meta))
    h = login("candidate1")
    app_id = _apply(client, h)
    _upload(client, h, app_id, meta["file"], cv_bytes(meta))
    hr = login("hr")
    plain = client.get(f"/applications/{app_id}/profile", headers=hr).json()
    assert plain["original"] is None and plain["masked"] is not None
    full = client.get(f"/applications/{app_id}/profile?include_pii=true", headers=hr).json()
    assert full["original"]["email"] == meta["planted_pii"]["email"]
    assert db.scalar(select(AuditLog).where(AuditLog.action == "pii_viewed")) is not None
    assert client.get(f"/applications/{app_id}/profile", headers=h).status_code == 403  # candidates cannot read profiles


def test_every_invalid_file_is_rejected_with_its_code(client, login, fake_llm):
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "data/cvs/invalid"
    expected = json.loads((root / "expected_errors.json").read_text())
    h = login("candidate1")
    app_id = _apply(client, h)
    for name, text in expected.items():
        if not (root / name).exists():
            continue
        r = _upload(client, h, app_id, name, (root / name).read_bytes())
        assert r.status_code == 422, name
        assert r.json()["detail"]["code"] == text.split(" ")[0], name
    assert client.get(f"/applications/{app_id}", headers=h).json()["status"] == "applied"  # rejected files change nothing


def test_other_candidates_and_hr_cannot_upload(client, login, fake_llm):
    meta = load_meta(5)
    app_id = _apply(client, login("candidate1"))
    assert _upload(client, login("candidate2"), app_id, meta["file"], cv_bytes(meta)).status_code == 404
    assert _upload(client, login("hr"), app_id, meta["file"], cv_bytes(meta)).status_code == 403


def test_parser_failure_becomes_parse_failed_and_can_be_retried(client, login, db, fake_llm):
    meta = load_meta(5)
    h = login("candidate1")
    app_id = _apply(client, h)
    fake_llm.register("CVExtraction", "not json")
    r = _upload(client, h, app_id, meta["file"], cv_bytes(meta))
    assert r.status_code == 200 and r.json()["status"] == "parse_failed"
    fake_llm.responses.clear()
    fake_llm.register("CVExtraction", fake_for(meta))
    fake_llm.cache_enabled = False
    r = _upload(client, h, app_id, meta["file"], cv_bytes(meta))
    assert r.json()["parse_status"] == "parsed"
    history = [x.status for x in db.execute(select(__import__("app.models", fromlist=["StatusHistory"]).StatusHistory)).scalars()]
    assert history[:4] == ["applied", "parse_failed", "applied", "parsed"] and history[4] == "screened" and history[-1] in ("shortlisted", "hr_review")


def test_a_processed_application_rejects_a_second_cv(client, login, fake_llm):
    meta = load_meta(5)
    fake_llm.register("CVExtraction", fake_for(meta))
    h = login("candidate1")
    app_id = _apply(client, h)
    _upload(client, h, app_id, meta["file"], cv_bytes(meta))
    assert _upload(client, h, app_id, meta["file"], cv_bytes(meta)).status_code == 409


def test_duplicate_cv_is_flagged_not_rejected(client, login, db, fake_llm):
    meta = load_meta(5)
    fake_llm.register("CVExtraction", fake_for(meta))
    a1 = _apply(client, login("candidate1"))
    a2 = _apply(client, login("candidate2"))
    _upload(client, login("candidate1"), a1, meta["file"], cv_bytes(meta))
    _upload(client, login("candidate2"), a2, meta["file"], cv_bytes(meta))
    assert "duplicate_cv" in db.get(CandidateProfile, a2).flags


def test_injection_cv_is_flagged_in_the_profile(client, login, db, fake_llm):
    meta = load_meta(73)
    fake_llm.register("CVExtraction", fake_for(meta))
    h = login("candidate1")
    app_id = _apply(client, h)
    _upload(client, h, app_id, meta["file"], cv_bytes(meta))
    flags = db.get(CandidateProfile, app_id).flags
    assert "hidden_text" in flags


def test_audit_never_contains_personal_data(client, login, db, fake_llm):
    meta = load_meta(5)
    fake_llm.register("CVExtraction", fake_for(meta))
    h = login("candidate1")
    _upload(client, h, _apply(client, h), meta["file"], cv_bytes(meta))
    dump = json.dumps([r.details for r in db.scalars(select(AuditLog)).all()])
    for key in ("name", "email", "phone"):
        assert meta["planted_pii"][key] not in dump


def test_jobs_endpoint_lists_the_catalog(client, login):
    jobs = client.get("/jobs", headers=login("candidate1")).json()
    assert len(jobs) == 18 and {"job_id", "title", "title_ar", "tier"} <= set(jobs[0])
    assert client.get("/jobs").status_code == 401
