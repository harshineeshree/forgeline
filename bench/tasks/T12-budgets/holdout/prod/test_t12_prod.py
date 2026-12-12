def _status(client, month="2026-01"):
    return client.get("/budgets/status", params={"month": month}).json()


def test_no_budgets_yet(client):
    """The budget screen crashed for a new user who has not set any budgets."""
    r = client.get("/budgets/status", params={"month": "2026-01"})
    assert r.status_code == 200 and r.json() == []


def test_budget_without_spending(client):
    """A budget with no spending this month was missing from the status list."""
    client.post("/budgets", json={"category": "Rent", "monthly_limit": 900})
    assert _status(client) == [{"category": "Rent", "limit": 900.0, "spent": 0.0, "remaining": 900.0}]


def test_remaining_is_exact(client, add):
    """With a 10.00 budget and three 3.33 coffees, remaining showed 0.010000000000000675."""
    client.post("/budgets", json={"category": "Coffee", "monthly_limit": 10})
    for _ in range(3):
        add(category="Coffee", amount=3.33)
    assert _status(client)[0]["remaining"] == 0.01


def test_exactly_on_budget(client, add):
    """Spending exactly the limit showed a tiny negative remainder."""
    client.post("/budgets", json={"category": "Food", "monthly_limit": 12.3})
    add(category="Food", amount=12.3)
    assert _status(client)[0]["remaining"] == 0.0
