def _amounts(client, **params):
    return [e["amount"] for e in client.get("/expenses", params=params).json()]


def test_amounts_sort_as_numbers(client, add):
    """Sorting by amount put 100 before 9.99, as if the amounts were text."""
    for a in (10, 9.99, 100):
        add(amount=a)
    assert _amounts(client, sort="amount") == [9.99, 10.0, 100.0]


def test_same_day_expenses_keep_their_order(client, add):
    """Two expenses on the same day swapped places when I sorted newest first."""
    a = add(amount=1, date="2026-01-05")
    b = add(amount=2, date="2026-01-05")
    add(amount=3, date="2026-01-01")
    got = [e["id"] for e in client.get("/expenses", params={"sort": "date", "order": "desc"}).json()]
    assert got[:2] == [a["id"], b["id"]]


def test_capitalised_sort_name_is_an_error(client, add):
    """sort=Amount was silently ignored instead of telling me it was wrong."""
    add()
    assert client.get("/expenses", params={"sort": "Amount"}).status_code == 422


def test_dates_across_a_new_year(client, add):
    """New Year's Eve showed up after January 1st when sorting by date."""
    add(amount=2, date="2026-01-01")
    add(amount=1, date="2025-12-31")
    assert _amounts(client, sort="date") == [1.0, 2.0]
