def _week(client, year, week):
    return client.get("/summary/weekly", params={"year": year, "week": week})


def test_ac1_shape_and_iso_week(client, add):
    add(amount=3, date="2026-03-04")
    b = _week(client, 2026, 10).json()
    assert (b["year"], b["week"], b["start"], b["end"], b["total"]) == (2026, 10, "2026-03-02", "2026-03-08", 3.0)


def test_ac2_inclusive_range_and_categories(client, add):
    add(amount=1, category="Food", date="2026-06-08")
    add(amount=2.5, category="Food", date="2026-06-14")
    add(amount=4, category="Rent", date="2026-06-10")
    add(amount=100, date="2026-06-07")
    add(amount=100, date="2026-06-15")
    b = _week(client, 2026, 24).json()
    assert (b["start"], b["end"], b["total"], b["by_category"]) == (
        "2026-06-08", "2026-06-14", 7.5, {"Food": 3.5, "Rent": 4.0},
    )


def test_ac3_weeks_cross_years(client, add):
    add(amount=1, date="2025-12-29")
    add(amount=2, date="2027-01-01")
    add(amount=4, date="2025-12-28")
    w1 = _week(client, 2026, 1).json()
    assert (w1["start"], w1["end"], w1["total"]) == ("2025-12-29", "2026-01-04", 1.0)
    w53 = _week(client, 2026, 53).json()
    assert (w53["start"], w53["end"], w53["total"]) == ("2026-12-28", "2027-01-03", 2.0)
    assert _week(client, 2025, 52).json()["total"] == 4.0


def test_ac4_bad_weeks_and_years(client):
    assert _week(client, 2027, 53).status_code == 422
    for year, week in ((2026, 0), (2026, 54), (1899, 1), (2101, 1), (2026, "x")):
        assert _week(client, year, week).status_code == 422, (year, week)
    assert _week(client, 2026, 53).status_code == 200
