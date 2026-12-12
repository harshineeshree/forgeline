def test_unicode_note_round_trips(client, add):
    """I wrote "café ☕ with Priya" as a note and the expense page showed garbage instead."""
    e = add(note="café ☕ with Priya")
    assert client.get(f"/expenses/{e['id']}").json()["note"] == "café ☕ with Priya"


def test_empty_note_stays_empty(add):
    """I cleared the note box and saved; the expense came back with note null instead of an empty note."""
    assert add(note="")["note"] == ""


def test_explicit_null_note_is_accepted(add):
    """Our mobile app sends "note": null when there is no note, and the API refused the expense."""
    assert add(note=None)["note"] is None


def test_rejected_long_note_is_not_saved(client):
    """A 250-character note gave me an error, but the expense still showed up in my list."""
    client.post("/expenses", json={"amount": 5, "category": "Food", "date": "2026-01-15", "note": "z" * 250})
    assert client.get("/expenses").json() == []


def test_notes_do_not_change_the_summary(client, add):
    """After I added notes to some expenses my monthly total looked different."""
    add(amount=4, note="a")
    add(amount=6)
    assert client.get("/summary", params={"month": "2026-01"}).json()["total"] == 10.0
