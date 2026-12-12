KEY = "s3cret-key"
BODY = {"amount": 5, "category": "Food", "date": "2026-01-15"}


def test_empty_key_is_rejected(secured):
    """Sending an empty X-API-Key header let me add expenses."""
    assert secured.post("/expenses", json=BODY, headers={"X-API-Key": ""}).status_code == 401


def test_key_is_case_sensitive(secured):
    """A key in upper case was accepted although it is not the configured key."""
    assert secured.post("/expenses", json=BODY, headers={"X-API-Key": KEY.upper()}).status_code == 401


def test_header_name_is_case_insensitive(secured):
    """Our proxy lower-cases header names and every request was refused."""
    assert secured.post("/expenses", json=BODY, headers={"x-api-key": KEY}).status_code == 201


def test_refused_delete_keeps_the_expense(secured):
    """A refused delete still removed my expense."""
    eid = secured.post("/expenses", json=BODY, headers={"X-API-Key": KEY}).json()["id"]
    secured.delete(f"/expenses/{eid}", headers={"X-API-Key": "nope"})
    assert [e["id"] for e in secured.get("/expenses").json()] == [eid]
