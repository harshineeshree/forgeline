def _post(client, amount):
    return client.post("/expenses", json={"amount": amount, "category": "Food", "date": "2026-01-15"})


def test_ac1_zero_and_negative_amounts_are_rejected(client):
    assert _post(client, 0).status_code == 422
    assert _post(client, -5).status_code == 422


def test_ac2_amounts_over_one_million_are_rejected(client):
    assert _post(client, 1_000_000.01).status_code == 422
    assert _post(client, 2_500_000).status_code == 422


def test_ac3_smallest_and_largest_valid_amounts_are_accepted(client):
    assert _post(client, 0.01).status_code == 201
    assert _post(client, 1_000_000).status_code == 201


def test_ac4_rejected_expenses_are_not_stored(client):
    _post(client, -1)
    _post(client, 1_000_001)
    assert client.get("/expenses").json() == []
