from fastapi.testclient import TestClient

from app.main import create_app

BODY = {"amount": 12.5, "category": "Food", "date": "2026-01-15", "description": "lunch"}


def test_ac1_retry_returns_the_same_expense(client):
    first = client.post("/expenses", json=BODY, headers={"Idempotency-Key": "k-1"})
    again = client.post("/expenses", json=BODY, headers={"Idempotency-Key": "k-1"})
    assert first.status_code == again.status_code == 201
    assert again.json()["id"] == first.json()["id"]
    assert len(client.get("/expenses").json()) == 1


def test_ac2_without_a_key_every_post_creates(client):
    client.post("/expenses", json=BODY)
    client.post("/expenses", json=BODY)
    assert len(client.get("/expenses").json()) == 2


def test_ac3_same_key_with_a_different_body_conflicts(client):
    client.post("/expenses", json=BODY, headers={"Idempotency-Key": "k-2"})
    r = client.post("/expenses", json={**BODY, "amount": 99}, headers={"Idempotency-Key": "k-2"})
    assert r.status_code == 409
    assert [e["amount"] for e in client.get("/expenses").json()] == [12.5]


def test_ac4_keys_survive_a_restart(tmp_path):
    db = str(tmp_path / "ledger.db")
    first = TestClient(create_app(db)).post("/expenses", json=BODY, headers={"Idempotency-Key": "k-3"}).json()
    second = TestClient(create_app(db))
    assert second.post("/expenses", json=BODY, headers={"Idempotency-Key": "k-3"}).json()["id"] == first["id"]
    assert len(second.get("/expenses").json()) == 1
