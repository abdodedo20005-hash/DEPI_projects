from app.models import Application, CandidateProfile


def _profile_application(client, login, db, status="screened"):
    candidate = login("candidate1")
    application_id = client.post("/applications", json={"job_id": "data_analyst"}, headers=candidate).json()["id"]
    application = db.get(Application, application_id)
    application.status = status
    db.add(CandidateProfile(application_id=application_id, parse_status="parsed",
                            masked_json={"skills": ["SQL", "Power BI"], "experience": [],
                                         "education": [], "projects": [], "languages": [],
                                         "raw_text": "Wrote SQL queries and built Power BI dashboards",
                                         "flags": []}))
    db.commit()
    return application_id


def test_score_rank_and_compare(client, login, db):
    application_id = _profile_application(client, login, db)
    hr = login("hr")
    scored = client.post(f"/hr/applications/{application_id}/score", headers=hr)
    assert scored.status_code == 200
    assert 0 <= scored.json()["total"] <= 100
    ranked = client.get("/hr/jobs/data_analyst/ranking", headers=hr)
    assert ranked.status_code == 200 and ranked.json()[0]["application_id"] == application_id
    compared = client.get("/hr/applications/compare",
                          params={"application_id": application_id, "other_application_id": application_id},
                          headers=hr)
    assert compared.status_code == 200 and len(compared.json()["candidates"]) == 2


def test_hr_decisions_require_role_and_written_reason(client, login, db):
    application_id = _profile_application(client, login, db, status="hr_review")
    candidate = login("candidate1")
    assert client.post(f"/hr/applications/{application_id}/approve", headers=candidate).status_code == 403

    hr = login("hr")
    rejected = client.post(f"/hr/applications/{application_id}/reject", json={"reason": " "}, headers=hr)
    assert rejected.status_code == 422
    rejected = client.post(f"/hr/applications/{application_id}/reject",
                           json={"reason": "Insufficient verified evidence"}, headers=hr)
    assert rejected.status_code == 200
    assert db.get(Application, application_id).status == "rejected"


def test_hr_can_approve_to_shortlisted(client, login, db):
    application_id = _profile_application(client, login, db, status="screened")
    result = client.post(f"/hr/applications/{application_id}/approve", headers=login("hr"))
    assert result.status_code == 200
    assert db.get(Application, application_id).status == "shortlisted"
