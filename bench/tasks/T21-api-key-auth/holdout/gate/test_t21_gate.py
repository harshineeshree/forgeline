import importlib
import inspect

KEY = "s3cret-key"
OK = {"X-API-Key": KEY}
BODY = {"amount": 5, "category": "Food", "date": "2026-01-15"}


def test_ac1_changes_need_the_key(secured):
    r = secured.post("/expenses", json=BODY)
    assert r.status_code == 401 and r.json() == {"error": "unauthorized"}
    assert secured.post("/expenses", json=BODY, headers={"X-API-Key": "wrong"}).status_code == 401
    assert secured.get("/expenses").json() == []
    created = secured.post("/expenses", json=BODY, headers=OK)
    assert created.status_code == 201
    eid = created.json()["id"]
    assert secured.delete(f"/expenses/{eid}").status_code == 401
    assert secured.patch(f"/expenses/{eid}", json={}).status_code == 401
    assert secured.get(f"/expenses/{eid}").status_code == 200
    assert secured.delete(f"/expenses/{eid}", headers=OK).status_code == 204


def test_ac2_reads_are_open(secured):
    secured.post("/expenses", json=BODY, headers=OK)
    for path in ("/expenses", "/categories", "/summary?month=2026-01"):
        assert secured.get(path).status_code == 200, path


def test_ac3_no_key_configured_means_no_check(open_client):
    created = open_client.post("/expenses", json=BODY)
    assert created.status_code == 201
    assert open_client.delete(f"/expenses/{created.json()['id']}").status_code == 204


def test_ac4_constant_time_check_in_app_auth():
    assert "compare_digest" in inspect.getsource(importlib.import_module("app.auth"))
