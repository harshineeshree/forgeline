def _week(client, year, week):
    return client.get("/summary/weekly", params={"year": year, "week": week}).json()


def test_new_years_day_in_the_previous_iso_year(client, add):
    """My 1 January 2021 expense did not show up in any week; it belongs to 2020 week 53."""
    add(amount=9, date="2021-01-01")
    w = _week(client, 2020, 53)
    assert (w["start"], w["end"], w["total"]) == ("2020-12-28", "2021-01-03", 9.0)


def test_the_example_week(client, add):
    """Week 2 of 2026 showed the wrong days."""
    w = _week(client, 2026, 2)
    assert (w["start"], w["end"]) == ("2026-01-05", "2026-01-11")


def test_empty_week(client):
    """A week without expenses returned an error instead of zero."""
    w = _week(client, 2026, 30)
    assert (w["total"], w["by_category"]) == (0.0, {})


def test_cents_add_up(client, add):
    """Ten-paise and twenty-paise items added up to 0.30000000000000004."""
    add(amount=0.1, date="2026-01-05")
    add(amount=0.2, date="2026-01-06")
    assert _week(client, 2026, 2)["total"] == 0.3
