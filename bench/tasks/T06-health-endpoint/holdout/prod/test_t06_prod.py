from fastapi.testclient import TestClient

from app.main import create_app


def test_count_on_a_file_database(tmp_path):
    """On our server /health said 0 expenses although the ledger file has data."""
    db = str(tmp_path / "ledger.db")
    TestClient(create_app(db)).post("/expenses", json={"amount": 5, "category": "Food", "date": "2026-01-15"})
    assert TestClient(create_app(db)).get("/health").json()["expenses"] == 1


def test_count_covers_every_month(client, add):
    """The count only seemed to include this month's expenses."""
    for d in ("2025-12-31", "2026-01-01", "2026-07-04"):
        add(date=d)
    assert client.get("/health").json()["expenses"] == 3


def test_health_does_not_touch_data(client, add):
    """Our monitor calls /health every minute; it must never add or change expenses."""
    add()
    before = client.get("/expenses").json()
    for _ in range(3):
        client.get("/health")
    assert client.get("/expenses").json() == before
