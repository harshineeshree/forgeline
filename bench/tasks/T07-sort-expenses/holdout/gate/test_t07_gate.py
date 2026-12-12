def _amounts(client, **params):
    return [e["amount"] for e in client.get("/expenses", params=params).json()]


def _three(add):
    add(amount=30, date="2026-01-02")
    add(amount=10, date="2026-01-03")
    add(amount=20, date="2026-01-01")


def test_ac1_sort_by_amount_and_by_date(client, add):
    _three(add)
    assert _amounts(client, sort="amount") == [10.0, 20.0, 30.0]
    assert _amounts(client, sort="date") == [20.0, 30.0, 10.0]


def test_ac2_descending_and_explicit_ascending(client, add):
    _three(add)
    assert _amounts(client, sort="amount", order="desc") == [30.0, 20.0, 10.0]
    assert _amounts(client, sort="date", order="desc") == [10.0, 30.0, 20.0]
    assert _amounts(client, sort="amount", order="asc") == [10.0, 20.0, 30.0]


def test_ac3_ties_keep_creation_order(client, add):
    first = add(amount=5)
    add(amount=1)
    second = add(amount=5)
    for order in ("asc", "desc"):
        got = client.get("/expenses", params={"sort": "amount", "order": order}).json()
        assert [e["id"] for e in got if e["amount"] == 5.0] == [first["id"], second["id"]], order


def test_ac4_default_order_and_bad_values(client, add):
    for a in (3, 1, 2):
        add(amount=a)
    assert _amounts(client) == [3.0, 1.0, 2.0]
    assert client.get("/expenses", params={"sort": "category"}).status_code == 422
    assert client.get("/expenses", params={"sort": "amount", "order": "down"}).status_code == 422
