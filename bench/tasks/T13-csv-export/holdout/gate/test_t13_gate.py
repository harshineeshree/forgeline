import csv
import io


def _rows(client):
    return list(csv.reader(io.StringIO(client.get("/expenses.csv").text)))


def test_ac1_csv_with_header(client):
    r = client.get("/expenses.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.text.splitlines()[0] == "id,date,category,amount,description"


def test_ac2_rows_in_order_with_two_decimals(client, add):
    a = add(amount=12.5, category="Food", date="2026-01-05", description="lunch")
    b = add(amount=3, category="Transport", date="2026-01-06", description="bus")
    assert _rows(client)[1:] == [
        [str(a["id"]), "2026-01-05", "Food", "12.50", "lunch"],
        [str(b["id"]), "2026-01-06", "Transport", "3.00", "bus"],
    ]


def test_ac3_special_characters_round_trip(client, add):
    tricky = 'dinner, "fancy"\nwith the team'
    add(description=tricky, category="Eating, Out")
    row = _rows(client)[1]
    assert (row[2], row[4]) == ("Eating, Out", tricky)


def test_ac4_empty_export_is_just_the_header(client):
    assert _rows(client) == [["id", "date", "category", "amount", "description"]]
