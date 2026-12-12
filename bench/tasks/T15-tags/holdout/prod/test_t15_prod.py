def test_tags_with_inner_spaces(add):
    """A tag like "road trip" lost its space."""
    assert add(tags=["Road Trip"])["tags"] == ["road trip"]


def test_one_tag_on_many_expenses(client, add):
    """Only the most recent expense showed up under the "work" tag."""
    ids = [add(tags=["work"])["id"] for _ in range(3)]
    assert [e["id"] for e in client.get("/expenses", params={"tag": "work"}).json()] == ids


def test_no_partial_tag_matches(client, add):
    """Filtering by "trip" also listed expenses tagged "trips"."""
    add(tags=["trips"])
    assert client.get("/expenses", params={"tag": "trip"}).json() == []


def test_filtered_expenses_keep_all_their_tags(client, add):
    """In the "work" view my expense only showed the "work" tag, not its other tags."""
    add(tags=["work", "client-a"])
    assert client.get("/expenses", params={"tag": "work"}).json()[0]["tags"] == ["client-a", "work"]
