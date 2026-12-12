def _rule(client, **fields):
    body = {"amount": 100, "category": "Rent", "description": "flat", "start": "2026-01-31", "frequency": "monthly"}
    r = client.post("/recurring", json={**body, **fields})
    assert r.status_code == 201, r.text
    return r.json()


def _materialize(client, until):
    return client.post("/recurring/materialize", params={"until": until})


def _dates(client):
    return sorted(e["date"] for e in client.get("/expenses").json())


def test_ac1_create_a_rule(client):
    rule = _rule(client)
    assert isinstance(rule["id"], int) and (rule["frequency"], rule["start"]) == ("monthly", "2026-01-31")
    body = {"amount": 1, "category": "X", "description": "", "start": "2026-01-01", "frequency": "daily"}
    assert client.post("/recurring", json=body).status_code == 422


def test_ac2_weekly_and_monthly_occurrences(client):
    _rule(client, start="2026-01-05", frequency="weekly", amount=3, category="Transport")
    _rule(client, start="2026-01-10", frequency="monthly")
    r = _materialize(client, "2026-02-10")
    assert r.status_code == 200 and r.json() == {"created": 8}
    assert _dates(client) == sorted([
        "2026-01-05", "2026-01-12", "2026-01-19", "2026-01-26", "2026-02-02", "2026-02-09",
        "2026-01-10", "2026-02-10",
    ])


def test_ac3_month_end_days(client):
    _rule(client, start="2026-01-31")
    _materialize(client, "2026-04-30")
    assert _dates(client) == ["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30"]


def test_ac4_no_duplicates(client):
    _rule(client, start="2026-01-01", frequency="weekly")
    assert _materialize(client, "2026-01-15").json() == {"created": 3}
    assert _materialize(client, "2026-01-15").json() == {"created": 0}
    assert _materialize(client, "2026-01-10").json() == {"created": 0}
    assert _materialize(client, "2026-01-29").json() == {"created": 2}
    assert len(client.get("/expenses").json()) == 5


def test_ac5_materialized_expenses_are_ordinary(client):
    _rule(client, start="2026-01-01", amount=12.5, category="Gym", description="membership")
    _materialize(client, "2026-01-31")
    [e] = client.get("/expenses").json()
    assert (e["amount"], e["category"], e["description"], e["date"]) == (12.5, "Gym", "membership", "2026-01-01")
    assert client.get("/summary", params={"month": "2026-01"}).json()["by_category"] == {"Gym": 12.5}
