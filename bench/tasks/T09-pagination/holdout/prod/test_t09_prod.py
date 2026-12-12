def test_offset_past_the_end(client, add):
    """Opening page 5 when there are only 3 expenses showed an error instead of an empty page."""
    for _ in range(3):
        add()
    r = client.get("/expenses", params={"offset": 10, "limit": 2})
    assert r.status_code == 200 and r.json() == [] and r.headers["X-Total-Count"] == "3"


def test_header_on_an_empty_ledger(client):
    """The X-Total-Count header was missing for a brand-new ledger, and our pager crashed."""
    assert client.get("/expenses").headers["X-Total-Count"] == "0"


def test_pages_cover_every_expense_once(client, add):
    """Paging through two at a time showed one expense twice and skipped another."""
    ids = [add(amount=a)["id"] for a in range(1, 6)]
    seen = []
    for offset in (0, 2, 4):
        seen += [e["id"] for e in client.get("/expenses", params={"limit": 2, "offset": offset}).json()]
    assert seen == ids


def test_total_follows_deletes(client, add):
    """After deleting an expense the total in the header did not go down."""
    a = add()
    add()
    client.delete(f"/expenses/{a['id']}")
    assert client.get("/expenses", params={"limit": 1}).headers["X-Total-Count"] == "1"
