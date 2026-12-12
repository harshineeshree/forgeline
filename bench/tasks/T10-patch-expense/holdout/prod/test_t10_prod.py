def test_empty_patch_changes_nothing(client, add):
    """Our client sometimes sends an empty PATCH; it must not blank out my expense."""
    e = add(amount=7, description="tea")
    r = client.patch(f"/expenses/{e['id']}", json={})
    assert r.status_code == 200 and (r.json()["amount"], r.json()["description"]) == (7.0, "tea")


def test_patch_of_a_missing_id_creates_nothing(client):
    """PATCHing a stale id after a sync seemed to create a ghost expense."""
    client.patch("/expenses/5", json={"amount": 3})
    assert client.get("/expenses").json() == []


def test_patched_amount_keeps_its_cents(client, add):
    """I corrected an amount to 19.99 and it showed 19.98 afterwards."""
    e = add(amount=5)
    client.patch(f"/expenses/{e['id']}", json={"amount": 19.99})
    assert client.get(f"/expenses/{e['id']}").json()["amount"] == 19.99


def test_patch_touches_only_one_expense(client, add):
    """Editing one expense changed the category of another one too."""
    a = add(category="Food")
    b = add(category="Food")
    client.patch(f"/expenses/{a['id']}", json={"category": "Rent"})
    assert client.get(f"/expenses/{b['id']}").json()["category"] == "Food"
