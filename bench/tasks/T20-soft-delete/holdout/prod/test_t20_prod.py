def test_restore_puts_it_back_in_the_summary(client, add):
    """I restored an expense but my monthly total stayed lower."""
    e = add(amount=30)
    client.delete(f"/expenses/{e['id']}")
    client.post(f"/expenses/{e['id']}/restore")
    assert client.get("/summary", params={"month": "2026-01"}).json()["total"] == 30.0


def test_category_stays_while_other_expenses_use_it(client, add):
    """Deleting one Food expense removed the whole Food category."""
    a = add(category="Food")
    add(category="Food")
    client.delete(f"/expenses/{a['id']}")
    assert client.get("/categories").json() == ["Food"]


def test_include_deleted_false(client, add):
    """include_deleted=false still showed my deleted expenses."""
    e = add()
    client.delete(f"/expenses/{e['id']}")
    assert client.get("/expenses", params={"include_deleted": "false"}).json() == []


def test_restored_expense_keeps_its_place(client, add):
    """A restored expense jumped to the end of my list."""
    a, b, c = add(), add(), add()
    client.delete(f"/expenses/{a['id']}")
    client.post(f"/expenses/{a['id']}/restore")
    assert [e["id"] for e in client.get("/expenses").json()] == [a["id"], b["id"], c["id"]]
