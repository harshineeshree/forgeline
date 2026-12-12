HEADER = "date,category,amount,description\n"


def _import(client, text):
    return client.post("/expenses/import", content=text.encode("utf-8"), headers={"Content-Type": "text/csv"})


def test_ac1_valid_rows_are_imported_in_order(client):
    r = _import(client, HEADER + "2026-01-05,Food,12.50,lunch\n2026-01-06,Transport,3,\n")
    assert r.status_code == 200 and r.json() == {"created": 2, "errors": []}
    got = [(e["date"], e["category"], e["amount"], e["description"]) for e in client.get("/expenses").json()]
    assert got == [("2026-01-05", "Food", 12.5, "lunch"), ("2026-01-06", "Transport", 3.0, "")]


def test_ac2_invalid_rows_are_reported_and_skipped(client):
    text = HEADER + (
        "2026-01-05,Food,12.50,ok\n"
        "05/01/2026,Food,1,bad date\n"
        "2026-01-07,Food,-4,negative\n"
        "2026-01-08,,4,no category\n"
        "2026-01-09,Food,abc,not a number\n"
        "2026-01-10,Food\n"
        "2026-01-11,Rent,700,ok too\n"
    )
    body = _import(client, text).json()
    assert body["created"] == 2
    assert [e["row"] for e in body["errors"]] == [3, 4, 5, 6, 7]
    assert all(isinstance(e["error"], str) and e["error"] for e in body["errors"])
    assert [e["description"] for e in client.get("/expenses").json()] == ["ok", "ok too"]


def test_ac3_quoted_fields(client):
    text = HEADER + '2026-01-05,"Eating, Out",9.99,"dinner, ""fancy""\nwith the team"\n2026-01-06,Food,1,\n'
    assert _import(client, text).json() == {"created": 2, "errors": []}
    first = client.get("/expenses").json()[0]
    assert (first["category"], first["description"]) == ("Eating, Out", 'dinner, "fancy"\nwith the team')


def test_ac4_wrong_header_is_rejected(client):
    r = _import(client, "when,what,how much\n2026-01-05,Food,1\n")
    assert r.status_code == 400 and client.get("/expenses").json() == []
