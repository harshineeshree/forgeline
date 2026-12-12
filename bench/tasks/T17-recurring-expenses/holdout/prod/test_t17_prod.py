def _rule(client, **fields):
    body = {"amount": 50, "category": "Rent", "description": "", "start": "2026-01-01", "frequency": "monthly"}
    assert client.post("/recurring", json={**body, **fields}).status_code == 201


def _dates(client):
    return sorted(e["date"] for e in client.get("/expenses").json())


def test_leap_february(client):
    """My rent on the 30th was booked on 28 February 2028, but 2028 is a leap year."""
    _rule(client, start="2028-01-30")
    client.post("/recurring/materialize", params={"until": "2028-03-31"})
    assert _dates(client) == ["2028-01-30", "2028-02-29", "2028-03-30"]


def test_until_before_the_start(client):
    """Materializing up to a date before my rule starts created an expense anyway."""
    _rule(client, start="2026-06-01")
    assert client.post("/recurring/materialize", params={"until": "2026-05-31"}).json() == {"created": 0}
    assert client.get("/expenses").json() == []


def test_two_rules_on_the_same_day(client):
    """Netflix and Spotify both renew on the 5th, but only one of them was created."""
    _rule(client, start="2026-01-05", description="netflix")
    _rule(client, start="2026-01-05", description="spotify")
    client.post("/recurring/materialize", params={"until": "2026-01-31"})
    assert sorted(e["description"] for e in client.get("/expenses").json()) == ["netflix", "spotify"]


def test_weekly_across_new_year(client):
    """My weekly bus pass stopped at the end of December."""
    _rule(client, start="2025-12-29", frequency="weekly")
    client.post("/recurring/materialize", params={"until": "2026-01-12"})
    assert _dates(client) == ["2025-12-29", "2026-01-05", "2026-01-12"]
