"""F6: the security review, as tests.

Three sweeps:
  * every route in the OpenAPI schema requires a token (no route is accidentally public),
  * a role matrix: each route is reachable by the roles it is meant for and refused with 403 for the others,
  * object-level checks (IDOR): a candidate cannot touch another candidate's application, and an employee cannot touch
    an application at all,
plus the upload size limit at the API level and a committed-secrets scan.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.secrets_scan import scan  # noqa: E402

PASSWORD = "TestPass123!"
PUBLIC = {("post", "/auth/login"), ("post", "/auth/register"), ("get", "/auth/config"), ("get", "/health")}
PARAMS = {"application_id": "1", "job_id": "data_analyst", "user_id": "1"}


def _path(template: str) -> str:
    for name, value in PARAMS.items():
        template = template.replace("{" + name + "}", value)
    return template


def _routes():
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            yield method, path


# --------------------------------------------------------------- 1. no route is accidentally public
def test_every_route_requires_a_token():
    client = TestClient(app)
    reachable = []
    for method, path in _routes():
        if (method, path) in PUBLIC:
            continue
        response = client.request(method.upper(), _path(path), json={})
        if response.status_code != 401:
            reachable.append(f"{method.upper()} {path} -> {response.status_code}")
    assert not reachable, "these routes answered without a token:\n" + "\n".join(reachable)


def test_a_bad_token_is_refused_everywhere():
    client = TestClient(app)
    bad = {"Authorization": "Bearer not-a-real-token"}
    wrong = [f"{m.upper()} {p}" for m, p in _routes()
             if (m, p) not in PUBLIC and client.request(m.upper(), _path(p), json={}, headers=bad).status_code != 401]
    assert not wrong, "a forged token was not refused on:\n" + "\n".join(wrong)


# --------------------------------------------------------------- 2. role matrix
# (method, path, body, roles that must be allowed). Everyone else must get 403.
MATRIX = [
    ("get", "/auth/me", None, {"candidate", "employee", "hr", "admin"}),
    ("get", "/auth/profile", None, {"candidate", "employee", "hr", "admin"}),
    ("get", "/jobs", None, {"candidate", "employee", "hr", "admin"}),
    ("post", "/policy/ask", {"question": "annual leave"}, {"employee", "hr", "admin"}),
    ("post", "/jobs/ask", {"question": "OpenCV"}, {"candidate", "employee", "hr", "admin"}),
    ("get", "/rag/status", None, {"hr", "admin"}),
    ("get", "/hr/ping", None, {"hr", "admin"}),
    ("get", "/hr/applications", None, {"hr", "admin"}),
    ("get", "/hr/metrics", None, {"hr", "admin"}),
    ("get", "/hr/audit", None, {"hr", "admin"}),
    ("get", "/admin/ping", None, {"admin"}),
    ("get", "/admin/users", None, {"admin"}),
    ("patch", "/admin/users/{user_id}/role", {"role": "candidate"}, {"admin"}),
    ("get", "/admin/evaluations", None, {"hr", "admin"}),
    ("get", "/admin/rag/status", None, {"hr", "admin"}),
    ("post", "/admin/rag/reindex", None, {"admin"}),
    ("get", "/slots", None, {"candidate", "employee", "hr", "admin"}),
    ("post", "/slots", {"start_at": "2026-01-01T10:00:00+00:00", "end_at": "2026-01-01T11:00:00+00:00",
                        "interviewer": "HR"}, {"hr", "admin"}),
    ("get", "/slots/all", None, {"hr", "admin"}),
    ("get", "/applications/mine", None, {"candidate"}),
    ("post", "/applications", {"job_id": "data_analyst"}, {"candidate"}),
    ("get", "/applications/{application_id}", None, {"candidate", "hr", "admin"}),
    ("get", "/applications/{application_id}/status", None, {"candidate", "hr", "admin"}),
    ("get", "/applications/{application_id}/slot", None, {"candidate", "hr", "admin"}),
    ("post", "/applications/{application_id}/book", {"slot_id": 1}, {"candidate"}),
    ("post", "/applications/{application_id}/cv", None, {"candidate"}),
    ("get", "/applications/{application_id}/profile", None, {"hr", "admin"}),
    ("get", "/applications/{application_id}/agents", None, {"hr", "admin"}),
    ("post", "/hr/applications/{application_id}/score", None, {"hr", "admin"}),
    ("get", "/hr/jobs/{job_id}/ranking", None, {"hr", "admin"}),
    ("get", "/hr/applications/compare", None, {"hr", "admin"}),
    ("post", "/hr/applications/{application_id}/approve", None, {"hr", "admin"}),
    ("post", "/hr/applications/{application_id}/confirm-hire", None, {"hr", "admin"}),
    ("post", "/hr/applications/{application_id}/reject", {"reason": "not a fit"}, {"hr", "admin"}),
    ("post", "/admin/users", {"email": "new@tawzeef.example.com", "password": "TestPass123!",
                              "role": "employee"}, {"admin"}),
]
ALL_ROLES = ("candidate", "employee", "hr", "admin")
LOGIN = {"candidate": "candidate1", "employee": "employee", "hr": "hr", "admin": "admin"}


@pytest.mark.parametrize("method,path,body,allowed", MATRIX, ids=[f"{m} {p}" for m, p, _, _ in MATRIX])
def test_role_matrix(client, login, method, path, body, allowed):
    for role in ALL_ROLES:
        url = _path(path)
        if path.endswith("/cv"):  # the upload route needs a real file part, or it fails validation before the role check
            response = client.post(url, files={"file": ("cv.pdf", b"%PDF-1.4 tiny", "application/pdf")},
                                   headers=login(LOGIN[role]))
        else:
            response = client.request(method.upper(), url, json=body, headers=login(LOGIN[role]))
        if role in allowed:
            assert response.status_code not in (401, 403), f"{role} should reach {method} {path}: {response.status_code}"
        else:
            assert response.status_code == 403, f"{role} must be refused on {method} {path}: {response.status_code}"


def test_every_route_is_covered_by_the_matrix_or_is_deliberately_open_to_all_roles():
    """A new route must be added to the matrix above (or to PUBLIC) or this test fails."""
    covered = {(m, p) for m, p, _, _ in MATRIX}
    open_to_all = {("get", "/auth/me"), ("get", "/jobs"), ("post", "/jobs/ask"), ("get", "/slots")}
    missing = [f"{m.upper()} {p}" for m, p in _routes()
               if (m, p) not in PUBLIC and (m, p) not in covered and (m, p) not in open_to_all]
    assert not missing, "routes with no role coverage in the security review:\n" + "\n".join(missing)


# --------------------------------------------------------------- 3. object-level checks (IDOR)
def _apply(client, headers, job="data_analyst"):
    response = client.post("/applications", json={"job_id": job}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.mark.parametrize("method,suffix", [
    ("get", ""), ("get", "/status"), ("get", "/slot"), ("post", "/book"), ("post", "/cv"),
])
def test_another_candidate_cannot_touch_an_application(client, login, method, suffix):
    owner, stranger = login("candidate1"), login("candidate2")
    application_id = _apply(client, owner)
    url = f"/applications/{application_id}{suffix}"
    if suffix == "/cv":
        response = client.post(url, files={"file": ("cv.pdf", b"%PDF-1.4 tiny", "application/pdf")}, headers=stranger)
    else:
        response = client.request(method.upper(), url, json={"slot_id": 1}, headers=stranger)
    # 404, never 403: the answer must not reveal that someone else's application exists
    assert response.status_code == 404, f"{method} {url} -> {response.status_code}"


def test_an_employee_cannot_read_or_act_on_an_application(client, login):
    application_id = _apply(client, login("candidate1"))
    employee = login("employee")
    assert client.get(f"/applications/{application_id}", headers=employee).status_code == 403
    assert client.get(f"/applications/{application_id}/profile", headers=employee).status_code == 403
    assert client.post(f"/applications/{application_id}/book", json={"slot_id": 1}, headers=employee).status_code == 403


def test_hr_reads_any_application_and_the_attempts_are_audited(client, login):
    application_id = _apply(client, login("candidate1"))
    assert client.get(f"/applications/{application_id}", headers=login("hr")).status_code == 200
    client.get(f"/applications/{application_id}", headers=login("candidate2"))
    rows = client.get("/hr/audit?action=access_denied", headers=login("hr")).json()
    assert any(row["details"].get("reason") == "not_owner" for row in rows)


# --------------------------------------------------------------- 4. upload size limit at the API level
def test_a_too_large_cv_is_refused_by_the_api(client, login):
    application_id = _apply(client, login("candidate1"))
    big = b"x" * (6 * 1024 * 1024)  # the configured limit is 5 MB
    response = client.post(f"/applications/{application_id}/cv", files={"file": ("cv.pdf", big, "application/pdf")},
                           headers=login("candidate1"))
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "too_large"


# --------------------------------------------------------------- 5. no committed secrets
def test_no_secrets_are_committed():
    findings = scan(ROOT)
    assert not findings, "\n".join(f"{f['file']}:{f['line']}: {f['kind']}" for f in findings)
