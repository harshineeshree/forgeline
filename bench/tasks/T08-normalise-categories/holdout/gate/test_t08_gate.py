def test_ac1_category_is_normalised(add):
    assert add(category="  eating   OUT ")["category"] == "Eating Out"
    assert add(category="food")["category"] == "Food"


def test_ac2_normalised_name_is_shown_everywhere(client, add):
    e = add(category=" transport ", amount=4)
    assert client.get(f"/expenses/{e['id']}").json()["category"] == "Transport"
    assert client.get("/expenses").json()[0]["category"] == "Transport"
    assert client.get("/categories").json() == ["Transport"]
    assert client.get("/summary", params={"month": "2026-01"}).json()["by_category"] == {"Transport": 4.0}


def test_ac3_blank_category_is_rejected(client):
    for bad in ("", "   "):
        r = client.post("/expenses", json={"amount": 5, "category": bad, "date": "2026-01-15"})
        assert r.status_code == 422, repr(bad)


def test_ac4_variants_count_as_one_category(client, add):
    add(category="food", amount=1)
    add(category="FOOD ", amount=2)
    add(category=" Food", amount=3)
    assert client.get("/categories").json() == ["Food"]
    assert client.get("/summary", params={"month": "2026-01"}).json()["by_category"] == {"Food": 6.0}
