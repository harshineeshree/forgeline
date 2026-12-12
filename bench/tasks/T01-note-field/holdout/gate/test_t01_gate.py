from fastapi.testclient import TestClient

from app.main import create_app


def test_ac1_note_is_returned_everywhere(client, add):
    e = add(note="split with Sam")
    assert e["note"] == "split with Sam"
    assert client.get(f"/expenses/{e['id']}").json()["note"] == "split with Sam"
    assert [x["note"] for x in client.get("/expenses").json()] == ["split with Sam"]


def test_ac2_missing_note_is_null(client, add):
    e = add()
    assert e["note"] is None
    assert client.get(f"/expenses/{e['id']}").json()["note"] is None


def test_ac3_note_over_200_characters_is_rejected(client, add):
    r = client.post("/expenses", json={"amount": 5, "category": "Food", "date": "2026-01-15", "note": "x" * 201})
    assert r.status_code == 422
    assert add(note="y" * 200)["note"] == "y" * 200


def test_ac4_note_is_stored_in_the_database(tmp_path):
    db = str(tmp_path / "ledger.db")
    payload = {"amount": 5, "category": "Food", "date": "2026-01-15", "note": "kept"}
    assert TestClient(create_app(db)).post("/expenses", json=payload).status_code == 201
    assert TestClient(create_app(db)).get("/expenses").json()[0]["note"] == "kept"
