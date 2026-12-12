def _totals(client, year):
    return [m["total"] for m in client.get("/summary/monthly", params={"year": year}).json()["months"]]


def test_new_years_eve_and_day(client, add):
    """My New Year's Eve dinner showed up in January of the following year."""
    add(amount=50, date="2025-12-31")
    add(amount=20, date="2026-01-01")
    assert _totals(client, 2025)[11] == 50.0 and _totals(client, 2026)[0] == 20.0


def test_every_category_counts(client, add):
    """The monthly total only included one of my categories."""
    add(amount=1, category="Food", date="2026-05-02")
    add(amount=2, category="Rent", date="2026-05-03")
    assert _totals(client, 2026)[4] == 3.0


def test_leap_day(client, add):
    """An expense on 29 February 2024 vanished from the 2024 chart."""
    add(amount=8, date="2024-02-29")
    assert _totals(client, 2024)[1] == 8.0


def test_edge_years_are_allowed(client):
    """Asking for 1900 or 2100 gave an error although they are inside the allowed range."""
    for year in (1900, 2100):
        r = client.get("/summary/monthly", params={"year": year})
        assert r.status_code == 200 and len(r.json()["months"]) == 12
