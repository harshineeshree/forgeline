def _shares(client, add, amount, people):
    e = add(amount=amount)
    return client.get(f"/expenses/{e['id']}/split", params={"people": people}).json()["shares"]


def test_more_people_than_cents(client, add):
    """Splitting 0.03 between five friends crashed instead of giving three of us a cent."""
    assert _shares(client, add, 0.03, 5) == [0.01, 0.01, 0.01, 0.0, 0.0]


def test_large_bill(client, add):
    """Our 999,999.99 group booking split 7 ways did not add up to the bill."""
    shares = _shares(client, add, 999_999.99, 7)
    assert sum(round(s * 100) for s in shares) == 99_999_999 and len(shares) == 7


def test_fifty_people(client, add):
    """The office party for 50 people could not be split."""
    assert len(_shares(client, add, 500, 50)) == 50


def test_splitting_does_not_change_the_expense(client, add):
    """After splitting a bill its amount in my list had changed."""
    e = add(amount=100)
    client.get(f"/expenses/{e['id']}/split", params={"people": 3})
    assert [x["amount"] for x in client.get("/expenses").json()] == [100.0]
