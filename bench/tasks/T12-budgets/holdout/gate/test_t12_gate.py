def _status(client, month="2026-01"):
    return client.get("/budgets/status", params={"month": month}).json()


def test_ac1_create_and_replace_a_budget(client):
    r = client.post("/budgets", json={"category": "Food", "monthly_limit": 300})
    assert r.status_code == 201 and r.json() == {"category": "Food", "monthly_limit": 300.0}
    client.post("/budgets", json={"category": "Food", "monthly_limit": 250})
    assert [(s["category"], s["limit"]) for s in _status(client)] == [("Food", 250.0)]


def test_ac2_status_reports_spent_and_remaining(client, add):
    client.post("/budgets", json={"category": "Transport", "monthly_limit": 50})
    client.post("/budgets", json={"category": "Food", "monthly_limit": 100})
    add(category="Food", amount=30.5)
    add(category="Food", amount=80)
    add(category="Transport", amount=20)
    assert _status(client) == [
        {"category": "Food", "limit": 100.0, "spent": 110.5, "remaining": -10.5},
        {"category": "Transport", "limit": 50.0, "spent": 20.0, "remaining": 30.0},
    ]


def test_ac3_only_matching_category_and_month(client, add):
    client.post("/budgets", json={"category": "Food", "monthly_limit": 100})
    add(category="food", amount=5)
    add(category="Food", amount=7, date="2026-02-01")
    add(category="Food", amount=1, date="2026-01-31")
    assert _status(client) == [{"category": "Food", "limit": 100.0, "spent": 1.0, "remaining": 99.0}]


def test_ac4_bad_limit_and_month(client):
    for limit in (0, -5):
        assert client.post("/budgets", json={"category": "Food", "monthly_limit": limit}).status_code == 422
    assert client.get("/budgets/status", params={"month": "January"}).status_code == 422
