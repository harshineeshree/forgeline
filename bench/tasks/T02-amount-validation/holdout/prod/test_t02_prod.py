def _post(client, amount):
    return client.post("/expenses", json={"amount": amount, "category": "Food", "date": "2026-01-15"})


def test_tiny_negative_amount_is_rejected(client):
    """I typed -0.01 by mistake and it was saved like a refund."""
    assert _post(client, -0.01).status_code == 422


def test_amount_just_under_the_limit_is_accepted(client):
    """My 999,999.99 deposit was refused even though it is under the limit."""
    assert _post(client, 999_999.99).status_code == 201


def test_huge_amount_does_not_reach_the_summary(client, add):
    """Someone posted 10 million by accident and our January summary was ruined."""
    _post(client, 10_000_000)
    add(amount=5)
    assert client.get("/summary", params={"month": "2026-01"}).json()["total"] == 5.0


def test_negative_amount_sent_as_text_is_rejected(client):
    """Our import script sends amounts as strings; "-3" slipped through and was saved."""
    assert _post(client, "-3").status_code == 422
