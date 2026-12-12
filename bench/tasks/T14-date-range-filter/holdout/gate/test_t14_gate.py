def _amounts(client, **params):
    return [e["amount"] for e in client.get("/expenses", params=params).json()]


def _seed(add):
    for amount, d in ((1, "2026-01-01"), (2, "2026-01-15"), (3, "2026-01-31"), (4, "2026-02-01")):
        add(amount=amount, date=d)


def test_ac1_from_and_to_alone(client, add):
    _seed(add)
    assert _amounts(client, **{"from": "2026-01-15"}) == [2.0, 3.0, 4.0]
    assert _amounts(client, to="2026-01-15") == [1.0, 2.0]


def test_ac2_inclusive_range(client, add):
    _seed(add)
    assert _amounts(client, **{"from": "2026-01-15", "to": "2026-01-31"}) == [2.0, 3.0]
    assert _amounts(client, **{"from": "2026-01-31", "to": "2026-01-31"}) == [3.0]


def test_ac3_bad_dates(client):
    for params in ({"from": "2026/01/01"}, {"to": "2026-02-30"}, {"from": "yesterday"}):
        assert client.get("/expenses", params=params).status_code == 422, params


def test_ac4_from_after_to(client):
    assert client.get("/expenses", params={"from": "2026-02-01", "to": "2026-01-01"}).status_code == 422
