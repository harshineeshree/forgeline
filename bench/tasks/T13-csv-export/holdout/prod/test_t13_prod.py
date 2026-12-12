import csv
import io


def _rows(client):
    return list(csv.reader(io.StringIO(client.get("/expenses.csv").text)))


def test_unicode_survives(client, add):
    """Rupee signs and accents turned into question marks in the export."""
    add(description="₹ chai at café")
    assert _rows(client)[1][4] == "₹ chai at café"


def test_large_amounts_have_no_separators(client, add):
    """Excel split 1,234,567.80 into two columns; the export must not use thousands separators."""
    add(amount=1234567.8)
    assert _rows(client)[1][3] == "1234567.80"


def test_small_amounts_keep_two_decimals(client, add):
    """0.07 was exported as 0.7, which made my totals ten times too big."""
    add(amount=0.07)
    add(amount=0.1)
    assert [r[3] for r in _rows(client)[1:]] == ["0.07", "0.10"]


def test_deleted_expenses_are_not_exported(client, add):
    """An expense I had deleted still appeared in the CSV."""
    gone = add(description="gone")
    add(description="kept")
    client.delete(f"/expenses/{gone['id']}")
    assert [r[4] for r in _rows(client)[1:]] == ["kept"]
