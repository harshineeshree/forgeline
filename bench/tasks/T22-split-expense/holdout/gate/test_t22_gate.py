def _split(client, eid, people):
    return client.get(f"/expenses/{eid}/split", params={"people": people})


def test_ac1_one_share_per_person(client, add):
    e = add(amount=90)
    body = _split(client, e["id"], 6).json()
    assert body["expense_id"] == e["id"] and len(body["shares"]) == 6


def test_ac2_shares_add_up_exactly(client, add):
    cases = {
        (7.0, 3): [2.34, 2.33, 2.33],
        (0.05, 3): [0.02, 0.02, 0.01],
        (1234.57, 4): [308.65, 308.64, 308.64, 308.64],
        (19.99, 1): [19.99],
    }
    for (amount, people), expected in cases.items():
        e = add(amount=amount)
        shares = _split(client, e["id"], people).json()["shares"]
        assert shares == expected, (amount, people)
        assert sum(round(s * 100) for s in shares) == round(amount * 100)


def test_ac3_largest_first_and_even(client, add):
    e = add(amount=100.01)
    shares = _split(client, e["id"], 7).json()["shares"]
    assert shares == sorted(shares, reverse=True)
    assert round(max(shares) * 100) - round(min(shares) * 100) <= 1


def test_ac4_bad_people_and_missing_expense(client, add):
    e = add()
    for people in (0, 51, -1, "two"):
        assert _split(client, e["id"], people).status_code == 422, people
    assert _split(client, 999, 2).status_code == 404
