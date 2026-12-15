import pytest


@pytest.mark.parametrize("who,path,expected", [
    ("candidate1", "/hr/ping", 403), ("candidate1", "/hr/audit", 403), ("candidate1", "/hr/applications", 403),
    ("candidate1", "/admin/ping", 403), ("candidate1", "/admin/users", 403),
    ("employee", "/hr/ping", 403), ("employee", "/admin/ping", 403),
    ("hr", "/hr/ping", 200), ("hr", "/hr/audit", 200), ("hr", "/admin/ping", 403),
    ("admin", "/admin/ping", 200), ("admin", "/hr/ping", 200),
])
def test_role_matrix(client, login, who, path, expected):
    assert client.get(path, headers=login(who)).status_code == expected


def test_only_candidates_can_apply(client, login):
    for who in ("employee", "hr", "admin"):
        assert client.post("/applications", json={"job_id": "data_analyst"}, headers=login(who)).status_code == 403


def test_admin_can_create_hr_user(client, login):
    r = client.post("/admin/users", headers=login("admin"),
                    json={"email": "hr2@example.com", "password": "TestPass123!", "full_name": "HR Two", "role": "hr"})
    assert r.status_code == 201 and r.json()["role"] == "hr"


def test_denied_access_is_audited(client, login):
    client.get("/hr/ping", headers=login("candidate1"))
    rows = client.get("/hr/audit?action=access_denied", headers=login("hr")).json()
    assert rows and rows[0]["actor_role"] == "candidate" and rows[0]["entity"] == "/hr/ping"
