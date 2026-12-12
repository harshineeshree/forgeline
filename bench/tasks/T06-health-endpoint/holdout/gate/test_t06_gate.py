def test_ac1_health_is_ok(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_ac2_version_matches_the_app(client):
    assert client.get("/health").json()["version"] == client.app.version == "0.1.0"


def test_ac3_expense_count(client, add):
    assert client.get("/health").json()["expenses"] == 0
    e = add()
    add()
    assert client.get("/health").json()["expenses"] == 2
    client.delete(f"/expenses/{e['id']}")
    assert client.get("/health").json()["expenses"] == 1
