"""Regression tests for the 0.2.0 hardening pass.

Covered here: past interview slots are never offered or booked, HR can open a slot, failed logins are throttled,
the dashboard metrics endpoint, one score row per application, the admin evaluation summary and the audit filters.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.config import DEV_SECRET, DEV_SEED_PASSWORD, MIN_SECRET_LENGTH, Settings, settings
from app.models import Application, CandidateProfile, InterviewSlot, Score, User
from app.ratelimit import LoginRateLimiter, limiter
from app.scheduling.slots import SlotUnavailable, book_slot, list_free_slots

PASSWORD = "TestPass123!"


def _shortlisted_application(db, candidate_index: int = 0) -> Application:
    candidate = db.query(User).filter(User.role == "candidate").order_by(User.id).all()[candidate_index]
    application = Application(candidate_id=candidate.id, job_id="data_analyst", status="shortlisted")
    db.add(application)
    db.commit()
    return application


def _past_slot(db) -> InterviewSlot:
    start = datetime.now(timezone.utc) - timedelta(days=2)
    slot = InterviewSlot(start_at=start, end_at=start + timedelta(hours=1), interviewer="HR Team")
    db.add(slot)
    db.commit()
    return slot


# ------------------------------------------------------------------ slots
def test_past_slot_is_never_offered(db):
    slot = _past_slot(db)
    assert slot.id not in {row.id for row in list_free_slots(db)}


def test_past_slot_cannot_be_booked(db):
    application = _shortlisted_application(db)
    slot = _past_slot(db)
    with pytest.raises(SlotUnavailable):
        book_slot(db, application.id, slot.id)


def test_past_slot_booking_is_rejected_by_the_api(client, login, db):
    application = _shortlisted_application(db)
    slot = _past_slot(db)
    response = client.post(f"/applications/{application.id}/book", json={"slot_id": slot.id},
                           headers=login("candidate1"))
    assert response.status_code == 409


def test_hr_opens_a_slot_and_candidates_cannot(client, login, db):
    start = datetime.now(timezone.utc) + timedelta(days=3)
    payload = {"start_at": start.isoformat(), "end_at": (start + timedelta(minutes=45)).isoformat(),
               "interviewer": "Mona (HR)"}
    assert client.post("/slots", json=payload, headers=login("candidate1")).status_code == 403
    created = client.post("/slots", json=payload, headers=login("hr"))
    assert created.status_code == 201
    assert created.json()["interviewer"] == "Mona (HR)"
    listed = client.get("/slots", headers=login("candidate1")).json()
    assert created.json()["id"] in {row["id"] for row in listed}


def test_a_slot_in_the_past_cannot_be_created(client, login):
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    response = client.post("/slots", json={"start_at": start.isoformat()}, headers=login("hr"))
    assert response.status_code == 422


def test_all_slots_is_hr_only(client, login):
    assert client.get("/slots/all", headers=login("candidate1")).status_code == 403
    assert client.get("/slots/all", headers=login("hr")).status_code == 200


# ------------------------------------------------------------------ login throttling
def test_rate_limiter_counts_failures_inside_the_window():
    now = [1000.0]
    guard = LoginRateLimiter(max_attempts=3, window_seconds=60, clock=lambda: now[0])
    key = "someone@example.com|127.0.0.1"
    for _ in range(3):
        assert guard.retry_after(key) == 0
        guard.fail(key)
    assert guard.retry_after(key) > 0
    now[0] += 61  # the window has passed
    assert guard.retry_after(key) == 0


def test_successful_login_clears_the_counter():
    guard = LoginRateLimiter(max_attempts=1, window_seconds=60, clock=lambda: 500.0)
    guard.fail("a|b")
    assert guard.retry_after("a|b") > 0
    guard.reset("a|b")
    assert guard.retry_after("a|b") == 0


def test_repeated_failed_logins_are_throttled_with_retry_after(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "dev")  # throttling is off under APP_ENV=test
    limiter.clear()
    try:
        for _ in range(settings.login_max_attempts):
            attempt = client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": "wrong"})
            assert attempt.status_code == 401
        blocked = client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": PASSWORD})
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) > 0
    finally:
        limiter.clear()


def test_throttling_does_not_block_a_correct_password_below_the_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "dev")
    limiter.clear()
    try:
        client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": "wrong"})
        assert client.post("/auth/login", data={"username": "hr@tawzeef.example.com",
                                                "password": PASSWORD}).status_code == 200
    finally:
        limiter.clear()


def test_a_spoofed_forwarded_for_header_cannot_reset_the_throttle(client, monkeypatch):
    """Without TRUSTED_PROXY the key is the socket address, so rotating X-Forwarded-For buys nothing."""
    monkeypatch.setattr(settings, "app_env", "dev")
    monkeypatch.setattr(settings, "trusted_proxy", False)
    limiter.clear()
    try:
        for attempt in range(settings.login_max_attempts):
            failed = client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": "wrong"},
                                 headers={"X-Forwarded-For": f"10.0.0.{attempt}"})
            assert failed.status_code == 401
        blocked = client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": PASSWORD},
                              headers={"X-Forwarded-For": "10.0.0.250"})
        assert blocked.status_code == 429
    finally:
        limiter.clear()


def test_a_trusted_proxy_keeps_one_counter_per_client(client, monkeypatch):
    """With TRUSTED_PROXY on, the forwarded address is the key, so one noisy client cannot block another."""
    monkeypatch.setattr(settings, "app_env", "dev")
    monkeypatch.setattr(settings, "trusted_proxy", True)
    limiter.clear()
    try:
        for _ in range(settings.login_max_attempts):
            client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": "wrong"},
                        headers={"X-Forwarded-For": "203.0.113.7"})
        assert client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": PASSWORD},
                           headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 429
        assert client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": PASSWORD},
                           headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 200
    finally:
        limiter.clear()


# ------------------------------------------------------------------ metrics, scores, admin
def test_metrics_endpoint_is_hr_only_and_has_every_block(client, login):
    assert client.get("/hr/metrics", headers=login("candidate1")).status_code == 403
    metrics = client.get("/hr/metrics", headers=login("hr"))
    assert metrics.status_code == 200
    body = metrics.json()
    assert {"totals", "funnel", "volume", "time_to_interview_hours", "flags"} <= set(body)
    assert len(body["volume"]) == body["window_days"]
    assert body["funnel"][0]["status"] == "applied"
    assert body["volume"][-1]["date"] == datetime.now(timezone.utc).date().isoformat()  # the window ends today


def test_todays_applications_show_up_in_the_volume_chart(client, login):
    candidate = login("candidate1")
    assert client.post("/applications", json={"job_id": "data_analyst"}, headers=candidate).status_code == 201
    volume = client.get("/hr/metrics", headers=login("hr")).json()["volume"]
    assert volume[-1]["applications"] == 1


def test_scoring_twice_keeps_one_score_row(client, login, db):
    candidate = login("candidate1")
    application_id = client.post("/applications", json={"job_id": "data_analyst"}, headers=candidate).json()["id"]
    db.add(CandidateProfile(application_id=application_id, parse_status="parsed",
                            masked_json={"skills": ["SQL"], "experience": [], "education": [], "projects": [],
                                         "languages": [], "raw_text": "Wrote SQL queries", "flags": []}))
    db.commit()
    hr = login("hr")
    assert client.post(f"/hr/applications/{application_id}/score", headers=hr).status_code == 200
    assert client.post(f"/hr/applications/{application_id}/score", headers=hr).status_code == 200
    rows = db.query(Score).filter(Score.application_id == application_id).all()
    assert len(rows) == 1


def test_admin_evaluations_summary_is_admin_or_hr_only(client, login):
    assert client.get("/admin/evaluations", headers=login("candidate1")).status_code == 403
    response = client.get("/admin/evaluations", headers=login("admin"))
    assert response.status_code == 200
    body = response.json()
    assert "files" in body and "latest" in body


def test_admin_rag_status_reports_chunk_count(client, login):
    response = client.get("/admin/rag/status", headers=login("admin"))
    assert response.status_code == 200 and "chunks" in response.json()


def test_audit_log_can_be_filtered_by_action(client, login):
    client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": "nope"})
    hr = login("hr")
    everything = client.get("/hr/audit", headers=hr).json()
    failures = client.get("/hr/audit", params={"action": "login_failed"}, headers=hr).json()
    assert failures and all(row["action"] == "login_failed" for row in failures)
    assert len(failures) <= len(everything)


# ------------------------------------------------------------------ production guards
def test_production_refuses_the_development_secret():
    with pytest.raises(RuntimeError):
        Settings(app_env="production", jwt_secret=DEV_SECRET, seed_password="a-real-password").check_production()


def test_production_refuses_a_short_secret():
    with pytest.raises(RuntimeError):
        Settings(app_env="production", jwt_secret="short", seed_password="a-real-password").check_production()


def test_production_refuses_the_demo_seed_password():
    with pytest.raises(RuntimeError):
        Settings(app_env="production", jwt_secret="x" * MIN_SECRET_LENGTH, seed_password=DEV_SEED_PASSWORD).check_production()


def test_production_accepts_real_secrets():
    Settings(app_env="production", jwt_secret="y" * 40, seed_password="Str0ngPass!").check_production()


def test_insecure_defaults_names_the_development_settings():
    problems = Settings(app_env="dev", jwt_secret=DEV_SECRET, seed_password=DEV_SEED_PASSWORD).insecure_defaults()
    assert "JWT_SECRET" in problems and "SEED_PASSWORD" in problems
    assert Settings(app_env="dev", jwt_secret="z" * 40, seed_password="Str0ngPass!").insecure_defaults() == []


# ------------------------------------------------------------------ the web UI
def test_the_web_ui_is_served_by_the_api(client):
    index = client.get("/")
    assert index.status_code == 200 and "TawzeefAI" in index.text
    for asset in ("/assets/app.js", "/assets/styles.css", "/assets/favicon.svg"):
        assert client.get(asset).status_code == 200


def test_the_ui_folder_holds_the_new_frontend_and_no_streamlit_code():
    """Leftover Streamlit files from an older copy are allowed (update.py removes them): the app must not need them."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    ui = root / "ui"
    for name in ("index.html", "styles.css", "app.js", "favicon.svg"):
        assert (ui / name).is_file(), f"the frontend is missing {name}"
    for path in ui.glob("*.js"):
        assert "streamlit" not in path.read_text(encoding="utf-8").lower()
    for path in (root / "app").rglob("*.py"):
        assert "streamlit" not in path.read_text(encoding="utf-8").lower()
