"""X4: per-CV cost and latency are measured, recorded and shown on the evaluation page."""
from evaluation.run_cost import measure


def test_cost_and_latency_are_measured_per_cv():
    payload = measure(limit=3)
    rows = payload["results"]
    assert len(rows) == 3
    for row in rows:
        assert row["total_ms"] >= 0 and row["est_tokens"] > 0
        assert row["total_ms"] >= row["parse_ms"]
    summary = payload["summary"]
    assert summary["cvs"] == 3 and summary["median_ms"] is not None
    assert summary["total_est_cost_usd"] >= 0


def test_the_evaluation_endpoint_exposes_the_latest_cost_run(client, login, tmp_path, monkeypatch):
    from app.routers import admin

    payload = measure(limit=2)
    (tmp_path / "cost_latency_2026-01-01.json").write_text(__import__("json").dumps(payload), encoding="utf-8")
    monkeypatch.setattr(admin, "RESULTS_DIR", tmp_path)
    body = client.get("/admin/evaluations", headers=login("hr")).json()
    latest = body["latest"]["cost"]
    assert latest["summary"]["cvs"] == 2
    assert len(latest["table"]) == 2
