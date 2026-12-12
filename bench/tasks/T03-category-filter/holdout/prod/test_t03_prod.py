def test_multi_word_category(client, add):
    """Filtering by "Eating Out" returned nothing even though I have expenses in it."""
    add(category="Eating Out")
    add(category="Food")
    assert [e["category"] for e in client.get("/expenses", params={"category": "Eating Out"}).json()] == ["Eating Out"]


def test_no_partial_matches(client, add):
    """Filtering by "Foo" also showed my Food expenses."""
    add(category="Food")
    assert client.get("/expenses", params={"category": "Foo"}).json() == []


def test_filtered_list_keeps_creation_order(client, add):
    """The filtered list came back in a different order from the full list."""
    ids = [add(category="Food", amount=a)["id"] for a in (9, 1, 5)]
    add(category="Rent")
    assert [e["id"] for e in client.get("/expenses", params={"category": "Food"}).json()] == ids


def test_upper_case_filter(client, add):
    """Typing FOOD in capitals found nothing."""
    add(category="Food")
    assert len(client.get("/expenses", params={"category": "FOOD"}).json()) == 1
