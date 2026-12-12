from fastapi.testclient import TestClient

from app.main import create_app


def test_ac1_currency_is_returned(client, add):
    e = add(currency="USD")
    assert e["currency"] == "USD"
    assert client.get(f"/expenses/{e['id']}").json()["currency"] == "USD"
    assert client.get("/expenses").json()[0]["currency"] == "USD"


def test_ac2_currency_defaults_to_inr(add):
    assert add()["currency"] == "INR"


def test_ac3_other_currencies_are_rejected(client):
    for bad in ("GBP", "usd", None):
        r = client.post("/expenses", json={"amount": 5, "category": "Food", "date": "2026-01-15", "currency": bad})
        assert r.status_code == 422, bad
    assert client.get("/expenses").json() == []


def test_ac4_currency_is_stored(tmp_path):
    db = str(tmp_path / "ledger.db")
    payload = {"amount": 5, "category": "Food", "date": "2026-01-15", "currency": "EUR"}
    assert TestClient(create_app(db)).post("/expenses", json=payload).status_code == 201
    assert TestClient(create_app(db)).get("/expenses").json()[0]["currency"] == "EUR"
