"""The real journey, with no manual status edits: upload -> orchestrator -> HR -> interview booking."""
from tests.ingest.conftest import cv_bytes, load_meta


def _apply_and_upload(client, headers, n):
    meta = load_meta(n)
    app = client.post("/applications", json={"job_id": meta["target_job"]}, headers=headers)
    assert app.status_code == 201
    application_id = app.json()["id"]
    uploaded = client.post(f"/applications/{application_id}/cv", headers=headers,
                           files={"file": (meta["file"], cv_bytes(meta), "application/pdf")})
    assert uploaded.status_code == 200, uploaded.text
    return application_id, uploaded.json()


def _book(client, candidate, application_id):
    slots = client.get("/slots", headers=candidate)
    assert slots.status_code == 200 and slots.json()
    booked = client.post(f"/applications/{application_id}/book", json={"slot_id": slots.json()[0]["id"]}, headers=candidate)
    assert booked.status_code == 200, booked.text
    return booked.json()


def test_high_score_is_shortlisted_automatically_then_books_an_interview(client, login):
    candidate, hr = login("candidate1"), login("hr")
    application_id, body = _apply_and_upload(client, candidate, 17)  # strong data scientist
    assert body["parse_status"] == "parsed" and body["status"] == "shortlisted"
    ranking = client.get("/hr/jobs/data_scientist/ranking", headers=hr).json()
    assert ranking and ranking[0]["application_id"] == application_id and ranking[0]["total"] >= 60
    assert client.post(f"/hr/applications/{application_id}/approve", headers=hr).status_code == 200  # HR confirms
    assert _book(client, candidate, application_id)["status"] == "interview"
    history = [h["status"] for h in client.get(f"/applications/{application_id}/status", headers=candidate).json()["history"]]
    assert history == ["applied", "parsed", "screened", "shortlisted", "interview"]


def test_low_score_waits_for_hr_who_decides(client, login):
    candidate, hr = login("candidate1"), login("hr")
    application_id, body = _apply_and_upload(client, candidate, 9)  # weak data analyst
    assert body["status"] == "hr_review"  # never rejected by the system
    assert client.post(f"/applications/{application_id}/book", json={"slot_id": 1}, headers=candidate).status_code in (409, 403)
    assert client.post(f"/hr/applications/{application_id}/approve", headers=hr).status_code == 200
    assert _book(client, candidate, application_id)["status"] == "interview"


def test_hr_can_reject_only_with_a_written_reason(client, login):
    candidate, hr = login("candidate1"), login("hr")
    application_id, body = _apply_and_upload(client, candidate, 9)
    assert body["status"] == "hr_review"
    assert client.post(f"/hr/applications/{application_id}/reject", json={"reason": "  "}, headers=hr).status_code in (409, 422)
    rejected = client.post(f"/hr/applications/{application_id}/reject", json={"reason": "Missing the mandatory Data Visualization skill"}, headers=hr)
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
