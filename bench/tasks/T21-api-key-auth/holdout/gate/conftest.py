import pytest
from fastapi.testclient import TestClient

from app.main import create_app

KEY = "s3cret-key"


@pytest.fixture
def secured():
    return TestClient(create_app(api_key=KEY))


@pytest.fixture
def open_client():
    return TestClient(create_app())
