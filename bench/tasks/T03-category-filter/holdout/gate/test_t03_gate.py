def test_ac1_filter_returns_only_that_category(client, add):
    add(category="Food", amount=1)
    add(category="Transport", amount=2)
    add(category="Food", amount=3)
    got = client.get("/expenses", params={"category": "Food"}).json()
    assert [e["amount"] for e in got] == [1.0, 3.0]


def test_ac2_filter_ignores_case(client, add):
    add(category="Food")
    add(category="Transport")
    assert [e["category"] for e in client.get("/expenses", params={"category": "food"}).json()] == ["Food"]


def test_ac3_without_filter_everything_is_listed(client, add):
    a = add(category="Food")
    b = add(category="Transport")
    assert [e["id"] for e in client.get("/expenses").json()] == [a["id"], b["id"]]


def test_ac4_unknown_category_gives_an_empty_list(client, add):
    add(category="Food")
    r = client.get("/expenses", params={"category": "Travel"})
    assert r.status_code == 200 and r.json() == []
