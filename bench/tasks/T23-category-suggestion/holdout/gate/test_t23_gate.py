def _suggest(client, text):
    return client.get("/categories/suggest", params={"description": text}).json()["category"]


def test_ac1_keyword_table(client):
    cases = {
        "weekly groceries": "Food", "late dinner": "Food", "breakfast": "Food",
        "fuel refill": "Transport", "train ticket": "Transport",
        "electricity bill": "Housing", "internet plan": "Housing", "rent for march": "Housing",
        "doctor visit": "Health", "pharmacy run": "Health",
    }
    for text, expected in cases.items():
        assert _suggest(client, text) == expected, text


def test_ac2_case_and_whole_words(client):
    assert _suggest(client, "COFFEE!") == "Food"
    assert _suggest(client, "Taxi,") == "Transport"
    for text in ("buses are late", "metropolitan museum", "rental car"):
        assert _suggest(client, text) == "Other", text


def test_ac3_first_keyword_wins(client):
    assert _suggest(client, "taxi to the restaurant") == "Transport"
    assert _suggest(client, "restaurant then taxi") == "Food"


def test_ac4_other_empty_and_missing(client):
    assert _suggest(client, "birthday gift") == "Other"
    assert _suggest(client, "") == "Other"
    assert client.get("/categories/suggest").status_code == 422
