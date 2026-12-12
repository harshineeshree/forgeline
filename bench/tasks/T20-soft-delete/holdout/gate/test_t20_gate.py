def test_ac1_deleted_expenses_are_hidden(client, add):
    keep = add(category="Food", amount=1)
    gone = add(category="Rent", amount=500)
    assert client.delete(f"/expenses/{gone['id']}").status_code == 204
    assert [e["id"] for e in client.get("/expenses").json()] == [keep["id"]]
    assert client.get(f"/expenses/{gone['id']}").status_code == 404
    assert client.get("/categories").json() == ["Food"]
    s = client.get("/summary", params={"month": "2026-01"}).json()
    assert (s["total"], s["by_category"]) == (1.0, {"Food": 1.0})


def test_ac2_restore(client, add):
    e = add(amount=42, description="laptop bag")
    client.delete(f"/expenses/{e['id']}")
    r = client.post(f"/expenses/{e['id']}/restore")
    assert r.status_code == 200
    assert (r.json()["id"], r.json()["amount"], r.json()["description"]) == (e["id"], 42.0, "laptop bag")
    assert client.get(f"/expenses/{e['id']}").status_code == 200
    assert client.post(f"/expenses/{e['id']}/restore").status_code == 409
    assert client.post("/expenses/999/restore").status_code == 404


def test_ac3_include_deleted(client, add):
    a, b, c = add(), add(), add()
    client.delete(f"/expenses/{b['id']}")
    got = client.get("/expenses", params={"include_deleted": "true"}).json()
    assert [(e["id"], e["deleted"]) for e in got] == [(a["id"], False), (b["id"], True), (c["id"], False)]
    assert [e["deleted"] for e in client.get("/expenses").json()] == [False, False]


def test_ac4_delete_twice_or_missing(client, add):
    e = add()
    client.delete(f"/expenses/{e['id']}")
    assert client.delete(f"/expenses/{e['id']}").status_code == 404
    assert client.delete("/expenses/999").status_code == 404
