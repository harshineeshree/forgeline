def _suggest(client, text):
    return client.get("/categories/suggest", params={"description": text}).json()["category"]


def test_keyword_glued_to_digits(client):
    """"uber123" from my bank statement was not recognised as a ride."""
    assert _suggest(client, "UBER123 BLR") == "Transport"


def test_hyphenated_words(client):
    """"bus-pass" was suggested as Other."""
    assert _suggest(client, "monthly bus-pass") == "Transport"


def test_accented_letters_split_words(client):
    """"café coffee" did not suggest Food."""
    assert _suggest(client, "café coffee") == "Food"


def test_keyword_at_the_end_of_a_long_text(client):
    """A long description only found the category when the keyword was near the start."""
    assert _suggest(client, "picked up some things on the way home from the office and then medicine") == "Health"
