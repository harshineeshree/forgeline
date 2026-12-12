def test_ac1_get_missing_returns_json_error(client):
    r = client.get("/expenses/41")
    assert r.status_code == 404 and r.json() == {"error": "not_found", "message": "expense 41 not found"}


def test_ac2_delete_missing_returns_json_error(client):
    r = client.delete("/expenses/7")
    assert r.status_code == 404 and r.json() == {"error": "not_found", "message": "expense 7 not found"}


def test_ac3_delete_existing_then_again(client, add):
    e = add()
    assert client.delete(f"/expenses/{e['id']}").status_code == 204
    assert client.get("/expenses").json() == []
    r = client.delete(f"/expenses/{e['id']}")
    assert r.status_code == 404 and r.json()["error"] == "not_found"
