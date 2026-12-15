"""'Zero leaks' (R12): a candidate must never read another candidate's application."""


def _apply(client, headers, job="data_analyst"):
    r = client.post("/applications", json={"job_id": job}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_owner_hr_and_admin_can_read_others_cannot(client, login):
    a, b = login("candidate1"), login("candidate2")
    app_id = _apply(client, a)
    assert client.get(f"/applications/{app_id}", headers=a).status_code == 200
    assert client.get(f"/applications/{app_id}", headers=login("hr")).status_code == 200
    assert client.get(f"/applications/{app_id}", headers=login("admin")).status_code == 200
    assert client.get(f"/applications/{app_id}", headers=b).status_code == 404  # does not even reveal it exists
    assert client.get(f"/applications/{app_id}", headers=login("employee")).status_code == 403


def test_candidate_lists_only_own(client, login):
    a, b = login("candidate1"), login("candidate2")
    _apply(client, a, "data_analyst")
    _apply(client, b, "backend_developer")
    mine = client.get("/applications/mine", headers=a).json()
    assert len(mine) == 1 and mine[0]["job_id"] == "data_analyst"


def test_idor_attempt_is_audited(client, login):
    app_id = _apply(client, login("candidate1"))
    client.get(f"/applications/{app_id}", headers=login("candidate2"))
    rows = client.get("/hr/audit?action=access_denied", headers=login("hr")).json()
    assert any(r["details"].get("reason") == "not_owner" for r in rows)


def test_duplicate_application_and_unknown_job(client, login):
    a = login("candidate1")
    _apply(client, a)
    assert client.post("/applications", json={"job_id": "data_analyst"}, headers=a).status_code == 409
    assert client.post("/applications", json={"job_id": "no_such_job"}, headers=a).status_code == 404
