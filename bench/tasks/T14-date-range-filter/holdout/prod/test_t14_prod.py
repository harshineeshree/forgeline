def _amounts(client, **params):
    return [e["amount"] for e in client.get("/expenses", params=params).json()]


def test_range_across_new_year(client, add):
    """My holiday from 30 December to 2 January only showed the January expenses."""
    for amount, d in ((1, "2025-12-29"), (2, "2025-12-30"), (3, "2026-01-02"), (4, "2026-01-03")):
        add(amount=amount, date=d)
    assert _amounts(client, **{"from": "2025-12-30", "to": "2026-01-02"}) == [2.0, 3.0]


def test_leap_day_is_a_valid_bound(client, add):
    """Using 29 February 2024 as the start date was rejected as invalid."""
    add(amount=5, date="2024-02-29")
    assert _amounts(client, **{"from": "2024-02-29"}) == [5.0]


def test_empty_range(client, add):
    """A range with no expenses returned an error instead of an empty list."""
    add(date="2026-01-15")
    r = client.get("/expenses", params={"from": "2026-03-01", "to": "2026-03-31"})
    assert r.status_code == 200 and r.json() == []


def test_creation_order_is_kept(client, add):
    """Filtering by dates reordered my list by date."""
    add(amount=1, date="2026-01-20")
    add(amount=2, date="2026-01-10")
    assert _amounts(client, **{"from": "2026-01-01", "to": "2026-01-31"}) == [1.0, 2.0]
