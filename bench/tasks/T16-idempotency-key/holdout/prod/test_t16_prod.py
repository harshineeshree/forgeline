BODY = {"amount": 3, "category": "Transport", "date": "2026-02-02", "description": "metro"}


def test_different_keys_are_different_expenses(client):
    """Two separate purchases with different keys were merged into one."""
    client.post("/expenses", json=BODY, headers={"Idempotency-Key": "a"})
    client.post("/expenses", json=BODY, headers={"Idempotency-Key": "b"})
    assert len(client.get("/expenses").json()) == 2


def test_many_retries_still_one_expense(client):
    """On a bad train connection the app retried five times and I got five metro rides."""
    for _ in range(5):
        client.post("/expenses", json=BODY, headers={"Idempotency-Key": "retry"})
    assert len(client.get("/expenses").json()) == 1


def test_retry_returns_the_original_body(client):
    """The retried response showed different data from what was saved."""
    first = client.post("/expenses", json=BODY, headers={"Idempotency-Key": "same"}).json()
    again = client.post("/expenses", json=BODY, headers={"Idempotency-Key": "same"}).json()
    assert again == first
