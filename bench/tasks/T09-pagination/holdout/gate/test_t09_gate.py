def _ids(r):
    return [e["id"] for e in r.json()]


def _five(add):
    return [add(amount=a)["id"] for a in range(1, 6)]


def test_ac1_limit(client, add):
    ids = _five(add)
    assert _ids(client.get("/expenses", params={"limit": 2})) == ids[:2]


def test_ac2_offset_and_limit(client, add):
    ids = _five(add)
    assert _ids(client.get("/expenses", params={"offset": 3})) == ids[3:]
    assert _ids(client.get("/expenses", params={"limit": 2, "offset": 1})) == ids[1:3]


def test_ac3_total_count_header(client, add):
    _five(add)
    assert client.get("/expenses").headers["X-Total-Count"] == "5"
    assert client.get("/expenses", params={"limit": 2, "offset": 4}).headers["X-Total-Count"] == "5"


def test_ac4_bad_values(client, add):
    add()
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}, {"limit": "x"}):
        assert client.get("/expenses", params=params).status_code == 422, params
    assert client.get("/expenses", params={"limit": 100}).status_code == 200
