from sqlalchemy import select

from app.models import AuditLog


def test_employee_gets_a_cited_answer(client, login, indexed):
    r = client.post("/policy/ask", json={"question": "How many annual leave days do I get?"}, headers=login("employee"))
    body = r.json()
    assert r.status_code == 200 and body["found"] and "21 working days" in body["answer"]
    # the employee assistant answers from the policy corpus (data/knowledge/policy), and the citation must name the
    # exact document and section, not just a page of the old PDF
    src = body["sources"][0]
    assert src["doc"] == "02-leave-and-attendance.md" and "annual leave" in (src["section"] or "").lower()


def test_candidate_asks_about_jobs_but_not_about_hr_policy(client, login, indexed):
    candidate = login("candidate1")
    r = client.post("/jobs/ask", json={"question": "Which role needs OpenCV and YOLO?"}, headers=candidate)
    assert r.status_code == 200 and r.json()["found"] and "Computer Vision" in r.json()["answer"]
    assert client.post("/policy/ask", json={"question": "annual leave"}, headers=candidate).status_code == 403


def test_only_admin_can_rebuild_the_index_and_it_is_audited(client, login, db, indexed):
    assert client.post("/admin/rag/reindex", headers=login("hr")).status_code == 403
    assert client.post("/admin/rag/reindex", headers=login("candidate1")).status_code == 403
    r = client.post("/admin/rag/reindex", headers=login("admin"))
    assert r.status_code == 200 and r.json()["indexed"]["handbook"] >= 50
    assert db.scalar(select(AuditLog).where(AuditLog.action == "rag_reindexed")) is not None
    assert client.get("/rag/status", headers=login("hr")).json()["chunks"] > 150


def test_seed_builds_the_index(db):
    from app.seed import seed_rag
    assert seed_rag(db)["handbook"] >= 50
