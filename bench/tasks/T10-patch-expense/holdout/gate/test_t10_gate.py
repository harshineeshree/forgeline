def test_ac1_patch_changes_only_the_given_fields(client, add):
    e = add(amount=10, category="Food", date="2026-01-15", description="lunch")
    r = client.patch(f"/expenses/{e['id']}", json={"amount": 12.5})
    assert r.status_code == 200
    b = r.json()
    assert (b["id"], b["amount"], b["category"], b["date"], b["description"]) == (
        e["id"], 12.5, "Food", "2026-01-15", "lunch",
    )
    b = client.patch(f"/expenses/{e['id']}", json={"category": "Transport", "description": "bus"}).json()
    assert (b["amount"], b["category"], b["description"]) == (12.5, "Transport", "bus")


def test_ac2_change_is_stored(client, add):
    e = add(amount=10, date="2026-01-15")
    client.patch(f"/expenses/{e['id']}", json={"date": "2026-02-01", "amount": 3})
    got = client.get(f"/expenses/{e['id']}").json()
    assert (got["date"], got["amount"]) == ("2026-02-01", 3.0)
    assert client.get("/summary", params={"month": "2026-01"}).json()["total"] == 0.0
    assert client.get("/summary", params={"month": "2026-02"}).json()["total"] == 3.0


def test_ac3_invalid_values_change_nothing(client, add):
    e = add(amount=10, category="Food", date="2026-01-15")
    for bad in ({"amount": "lots"}, {"date": "15/01/2026"}, {"category": None}, {"amount": None}):
        assert client.patch(f"/expenses/{e['id']}", json=bad).status_code == 422, bad
    got = client.get(f"/expenses/{e['id']}").json()
    assert (got["amount"], got["category"], got["date"]) == (10.0, "Food", "2026-01-15")


def test_ac4_patch_missing_is_404(client):
    assert client.patch("/expenses/99", json={"amount": 1}).status_code == 404
