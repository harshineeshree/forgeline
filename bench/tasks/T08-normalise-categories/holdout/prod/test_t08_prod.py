def test_apostrophes(add):
    """"mcdonald's" was saved as "Mcdonald'S"."""
    assert add(category="mcdonald's")["category"] == "Mcdonald's"


def test_tabs_and_newlines(add):
    """Pasting a category from a spreadsheet kept a tab and a newline in the name."""
    assert add(category="\tgroceries\n")["category"] == "Groceries"


def test_hyphenated_words(add):
    """"self-care" came back as "Self-Care"; only the first letter of a word should change."""
    assert add(category="self-care")["category"] == "Self-care"


def test_already_normalised_names_are_unchanged(client, add):
    """My "Rent" category turned into something else after the update."""
    add(category="Rent")
    assert client.get("/categories").json() == ["Rent"]
