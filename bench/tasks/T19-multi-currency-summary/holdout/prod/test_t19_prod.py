def _summary(client, **params):
    return client.get("/summary", params={"month": "2026-01", **params}).json()


def test_euro_to_dollar(client, add):
    """A 1 euro coffee showed as 1.09 dollars; 90/83 is 1.0843..., so it should be 1.08."""
    add(amount=1, currency="EUR", category="Coffee")
    assert _summary(client, currency="USD")["by_category"] == {"Coffee": 1.08}


def test_rupee_only_month_is_unchanged(client, add):
    """After the update my all-rupee January summary changed."""
    add(amount=0.1)
    add(amount=0.2)
    s = _summary(client)
    assert (s["total"], s["currency"]) == (0.3, "INR")


def test_empty_month_in_dollars(client):
    """An empty month in USD returned an error instead of zero."""
    s = client.get("/summary", params={"month": "2030-01", "currency": "USD"}).json()
    assert (s["total"], s["by_category"], s["currency"]) == (0.0, {}, "USD")


def test_mixed_currencies_in_one_category(client, add):
    """One dollar plus 83 rupees of food should be 166 rupees."""
    add(amount=1, currency="USD")
    add(amount=83)
    assert _summary(client)["by_category"] == {"Food": 166.0}
