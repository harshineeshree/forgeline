def test_message_names_the_requested_id(client):
    """The 404 for expense 123456 mentioned some other id."""
    assert client.get("/expenses/123456").json()["message"] == "expense 123456 not found"


def test_opening_a_deleted_expense(client, add):
    """After deleting an expense, opening its old link gave an unhelpful "Not Found"."""
    e = add()
    client.delete(f"/expenses/{e['id']}")
    r = client.get(f"/expenses/{e['id']}")
    assert r.status_code == 404 and r.json() == {"error": "not_found", "message": f"expense {e['id']} not found"}


def test_deleting_a_missing_id_leaves_others_alone(client, add):
    """Deleting a stale id reported success; I want to know it was not there, and nothing else must go."""
    keep = add()
    assert client.delete("/expenses/999").status_code == 404
    assert [e["id"] for e in client.get("/expenses").json()] == [keep["id"]]


def test_id_zero(client):
    """/expenses/0 should be a normal not-found, not a crash."""
    r = client.get("/expenses/0")
    assert r.status_code == 404 and r.json()["error"] == "not_found"
