from fastapi.testclient import TestClient

from app.main import create_app

BASE = {"amount": 5, "category": "Food", "date": "2026-01-15"}


def test_ac1_tags_are_returned(client, add):
    e = add(tags=["trip", "work"])
    assert e["tags"] == ["trip", "work"]
    assert client.get(f"/expenses/{e['id']}").json()["tags"] == ["trip", "work"]
    plain = add()
    assert client.get(f"/expenses/{plain['id']}").json()["tags"] == []
    assert [x["tags"] for x in client.get("/expenses").json()] == [["trip", "work"], []]


def test_ac2_tags_are_normalised(add):
    assert add(tags=[" Work ", "trip", "WORK", "Goa"])["tags"] == ["goa", "trip", "work"]


def test_ac3_filter_by_tag(client, add):
    a = add(tags=["trip"])
    add(tags=["work"])
    c = add(tags=["Trip", "work"])
    assert [e["id"] for e in client.get("/expenses", params={"tag": " TRIP "}).json()] == [a["id"], c["id"]]
    assert client.get("/expenses", params={"tag": "none"}).json() == []


def test_ac4_tags_are_stored_and_follow_deletes(tmp_path):
    db = str(tmp_path / "ledger.db")
    first = TestClient(create_app(db))
    keep = first.post("/expenses", json={**BASE, "tags": ["trip"]}).json()
    gone = first.post("/expenses", json={**BASE, "tags": ["trip"]}).json()
    first.delete(f"/expenses/{gone['id']}")
    second = TestClient(create_app(db))
    assert second.get(f"/expenses/{keep['id']}").json()["tags"] == ["trip"]
    assert [e["id"] for e in second.get("/expenses", params={"tag": "trip"}).json()] == [keep["id"]]


def test_ac5_blank_tag_is_rejected(client):
    assert client.post("/expenses", json={**BASE, "tags": ["ok", "  "]}).status_code == 422
