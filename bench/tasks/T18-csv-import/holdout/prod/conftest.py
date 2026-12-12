import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client():
    return TestClient(create_app())


@pytest.fixture
def add(client):
    """Create an expense (defaults for every field, override any) and return its JSON."""

    def _add(**fields):
        payload = {"amount": 10.0, "category": "Food", "date": "2026-01-15", "description": "", **fields}
        r = client.post("/expenses", json=payload)
        assert r.status_code == 201, r.text
        return r.json()

    return _add
