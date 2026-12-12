def _months(client, year):
    return client.get("/summary/monthly", params={"year": year}).json()["months"]


def test_ac1_twelve_months_in_order(client):
    body = client.get("/summary/monthly", params={"year": 2026}).json()
    assert body["year"] == 2026
    assert [m["month"] for m in body["months"]] == [f"2026-{m:02d}" for m in range(1, 13)]


def test_ac2_empty_months_are_zero(client, add):
    add(amount=5, date="2026-03-10")
    assert [m["total"] for m in _months(client, 2026)] == [0.0, 0.0, 5.0] + [0.0] * 9


def test_ac3_only_that_year_and_exact_cents(client, add):
    add(amount=0.1, date="2026-01-01")
    add(amount=0.2, date="2026-01-31")
    add(amount=99, date="2025-01-15")
    add(amount=7, date="2027-01-01")
    months = _months(client, 2026)
    assert months[0]["total"] == 0.3 and sum(m["total"] for m in months[1:]) == 0.0


def test_ac4_bad_years(client):
    for params in ({}, {"year": 26}, {"year": 1899}, {"year": 2101}, {"year": "abc"}):
        assert client.get("/summary/monthly", params=params).status_code == 422, params
