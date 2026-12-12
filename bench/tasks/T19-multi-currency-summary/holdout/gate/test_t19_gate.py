def _summary(client, **params):
    return client.get("/summary", params={"month": "2026-01", **params}).json()


def test_ac1_currency_field(client, add):
    assert add(currency="USD")["currency"] == "USD"
    assert add()["currency"] == "INR"
    bad = {"amount": 1, "category": "Food", "date": "2026-01-15", "currency": "GBP"}
    assert client.post("/expenses", json=bad).status_code == 422


def test_ac2_summary_in_a_chosen_currency(client, add):
    add(amount=10, currency="USD", category="Travel")
    add(amount=170, category="Food")
    inr = _summary(client)
    assert (inr["currency"], inr["total"], inr["by_category"]) == ("INR", 1000.0, {"Food": 170.0, "Travel": 830.0})
    usd = _summary(client, currency="USD")
    assert (usd["currency"], usd["total"], usd["by_category"]) == ("USD", 12.05, {"Food": 2.05, "Travel": 10.0})


def test_ac3_round_half_even_once_per_category(client, add):
    add(amount=2.25, category="A")
    add(amount=6.75, category="B")
    add(amount=0.45, category="C")
    add(amount=0.45, category="C")
    s = _summary(client, currency="EUR")
    assert s["by_category"] == {"A": 0.02, "B": 0.08, "C": 0.01}
    assert s["total"] == 0.11


def test_ac4_unsupported_currency(client):
    for bad in ("GBP", "usd", ""):
        assert client.get("/summary", params={"month": "2026-01", "currency": bad}).status_code == 422, bad
