from sqlalchemy import select

from app.models import Application, AuditLog, HireConfirmation, User
from tests.conftest import PASSWORD


def test_admin_can_assign_every_role_while_candidate_and_hr_cannot(client, login, db):
    user = db.scalar(select(User).where(User.email == "candidate1@tawzeef.example.com"))
    url = f"/admin/users/{user.id}/role"
    for identity in ("candidate1", "employee", "hr"):
        assert client.patch(url, json={"role": "admin"}, headers=login(identity)).status_code == 403
    assert db.get(User, user.id).role == "candidate"
    for role in ("employee", "hr", "admin", "candidate"):
        response = client.patch(url, json={"role": role}, headers=login("admin"))
        assert response.status_code == 200
        assert response.json()["role"] == role
    events = db.scalars(select(AuditLog).where(AuditLog.action == "role_changed").order_by(AuditLog.id)).all()
    assert [event.details["new_role"] for event in events] == ["employee", "hr", "admin", "candidate"]
    assert all(event.actor_role == "admin" and event.actor_id and event.created_at for event in events)


def test_approval_and_booking_keep_candidate_role_and_final_hire_is_idempotent(client, login, db):
    candidate, hr = login("candidate1"), login("hr")
    application_id = client.post("/applications", json={"job_id": "data_analyst"}, headers=candidate).json()["id"]
    hire_url = f"/hr/applications/{application_id}/confirm-hire"
    assert client.post(hire_url, headers=candidate).status_code == 403
    assert client.post(hire_url, headers=hr).status_code == 409
    application = db.get(Application, application_id)
    application.status = "hr_review"
    db.commit()
    approval = client.post(f"/hr/applications/{application_id}/approve", headers=hr)
    assert approval.json()["status"] == "shortlisted"
    assert client.get("/auth/me", headers=candidate).json()["role"] == "candidate"
    slot = client.get("/slots", headers=candidate).json()[0]
    assert client.post(f"/applications/{application_id}/book", headers=candidate,
                       json={"slot_id": slot["id"]}).status_code == 200
    assert client.get("/auth/me", headers=candidate).json()["role"] == "candidate"

    for _ in range(2):
        response = client.post(hire_url, headers=hr)
        assert response.status_code == 200
        assert response.json()["status"] == "hired"
    assert client.get("/auth/me", headers=candidate).json()["role"] == "employee"
    assert db.get(Application, application_id).status == "hired"
    assert db.get(HireConfirmation, application_id) is not None
    events = db.scalars(select(AuditLog).where(AuditLog.action == "role_changed")).all()
    assert len(events) == 1
    assert events[0].actor_role == "hr"
    assert events[0].details == {"previous_role": "candidate", "new_role": "employee",
                                 "application_id": application_id}


def test_registration_ignores_a_user_supplied_role(client):
    email = "self-register@test.example"
    result = client.post("/auth/register", json={
        "email": email, "password": PASSWORD, "full_name": "Self Registered", "role": "admin",
    })
    assert result.status_code == 201
    assert result.json()["role"] == "candidate"
