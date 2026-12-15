def test_policy_and_job_ask_respect_roles(client, login):
    employee = login("employee")
    result = client.post("/policy/ask", json={"question": "annual leave"}, headers=employee)
    assert result.status_code == 200
    assert "found" in result.json()

    candidate = login("candidate1")
    result = client.post("/jobs/ask", json={"question": "SQL dashboards", "job_id": "data_analyst"},
                         headers=candidate)
    assert result.status_code == 200

    assert client.post("/policy/ask", json={"question": "annual leave"},
                       headers=candidate).status_code == 403
