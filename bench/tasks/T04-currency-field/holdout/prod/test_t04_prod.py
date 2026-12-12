def test_each_expense_keeps_its_own_currency(client, add):
    """I logged one expense in each currency and they all showed up as rupees."""
    for c in ("INR", "USD", "EUR"):
        add(currency=c)
    assert [e["currency"] for e in client.get("/expenses").json()] == ["INR", "USD", "EUR"]


def test_empty_currency_is_rejected(client):
    """Leaving the currency box empty saved an expense with a blank currency."""
    r = client.post("/expenses", json={"amount": 5, "category": "Food", "date": "2026-01-15", "currency": ""})
    assert r.status_code == 422


def test_padded_currency_is_rejected(client):
    """Our CSV tool sends " USD" with a leading space and it was saved as-is."""
    r = client.post("/expenses", json={"amount": 5, "category": "Food", "date": "2026-01-15", "currency": " USD"})
    assert r.status_code == 422 and client.get("/expenses").json() == []


def test_single_expense_view_shows_currency(client, add):
    """The detail page of my euro expense said INR."""
    add(currency="USD")
    e = add(currency="EUR")
    assert client.get(f"/expenses/{e['id']}").json()["currency"] == "EUR"
