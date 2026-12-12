HEADER = "date,category,amount,description\n"


def _import(client, text):
    return client.post("/expenses/import", content=text.encode("utf-8"), headers={"Content-Type": "text/csv"})


def test_windows_line_endings(client):
    """The CSV my bank gives me (saved on Windows) imported nothing."""
    text = "date,category,amount,description\r\n2026-01-05,Food,1,a\r\n2026-01-06,Food,2,b\r\n"
    assert _import(client, text).json() == {"created": 2, "errors": []}


def test_row_numbers_count_rows_not_lines(client):
    """After a description with a line break, the error pointed at the wrong row."""
    text = HEADER + '2026-01-05,Food,1,"two\nlines"\n2026-01-06,Food,zero,bad\n'
    assert [e["row"] for e in _import(client, text).json()["errors"]] == [3]


def test_header_only(client):
    """Importing a file with just the header gave me an error."""
    assert _import(client, HEADER).json() == {"created": 0, "errors": []}


def test_impossible_date(client):
    """A row dated 2026-02-30 was imported as if it were a real day."""
    body = _import(client, HEADER + "2026-02-30,Food,1,x\n").json()
    assert body["created"] == 0 and [e["row"] for e in body["errors"]] == [2]


def test_infinite_amount(client):
    """A row with amount "inf" crashed the whole import."""
    body = _import(client, HEADER + "2026-01-05,Food,inf,x\n2026-01-06,Food,2,y\n").json()
    assert body["created"] == 1 and [e["row"] for e in body["errors"]] == [2]


def test_many_rows(client):
    """Importing a year of expenses (200 rows) lost some of them."""
    rows = "".join(f"2026-01-{d % 28 + 1:02d},Food,{d + 1},r{d}\n" for d in range(200))
    assert _import(client, HEADER + rows).json()["created"] == 200
    assert len(client.get("/expenses").json()) == 200
