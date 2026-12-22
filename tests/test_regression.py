"""Independent catalogue and time oracles, plus repeatable safety regressions."""

import csv
import json
import math
from unittest.mock import patch

import pytest

from backend.commerce import CITIES, status, travel
from backend.constraints import exclusions, price_limit
from backend.db import ROOT, engine, query


@pytest.mark.parametrize(
    "age,expected",
    [
        (0, "Placed"),
        (29.999, "Placed"),
        (30, "Confirmed"),
        (119.999, "Confirmed"),
        (120, "Preparing"),
        (779, "Preparing"),
        (780, "Out for delivery"),
        (1200, "Delivered"),
    ],
)
def test_order_clock(age, expected):
    order = {"cancelled": False, "created": 1000, "minutes": 20}
    with patch("backend.commerce.time.time", return_value=1000 + age):
        assert status(order) == expected
        assert status({**order, "cancelled": True}) == "Cancelled"


@pytest.mark.parametrize("table,count", [("restaurants", 120), ("dishes", 3000)])
def test_imported_catalogue(table, count):
    path = ROOT / "data" / table
    records = json.loads(path.with_suffix(".json").read_text(encoding="utf8"))
    with path.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as f:
        csv_records = list(csv.DictReader(f))
    with engine.connect() as db:
        stored = query(db, f"select * from {table} order by id").mappings().all()
    assert len(stored) == len(csv_records) == len(records) == count
    for source, row, db_row in zip(records, csv_records, stored, strict=True):
        assert dict(db_row) == source
        for k, v in source.items():
            if k == "allergens":
                assert ";".join(v) == row[k]
            elif isinstance(v, float):
                assert float(row[k]) == v
            else:
                assert str(v) == row[k]


def test_every_restaurant_travel_time():
    for r in json.loads((ROOT / "data/restaurants.json").read_text(encoding="utf8")):
        lat, lng = CITIES[r["city"]]
        a, b, dl = map(math.radians, [lat, r["lat"], lng - r["lng"]])
        km = 6371 * math.acos(
            math.sin(a) * math.sin(b) + math.cos(a) * math.cos(b) * math.cos(dl)
        )
        assert travel(r, {"lat": lat, "lng": lng}) == math.ceil(3 * km)
        assert travel(r, r) == 0


@pytest.mark.parametrize(
    "text,limit",
    [
        ("within 300", 300),
        ("under rs. 150", 149),
        ("below ₹350", 349),
        ("under 30 minutes", None),
        ("inr 100", 100),
        ("up to 250", 250),
        ("budget of 400", 400),
        ("max 0", 0),
    ],
)
def test_money(text, limit):
    assert price_limit(text) == limit


@pytest.mark.parametrize(
    "text,expected",
    [
        ("milk allergy", {"dairy"}),
        ("without cashews", {"tree_nut"}),
        ("nut free", {"tree_nut", "peanut"}),
        ("peanut-free", {"peanut"}),
        ("allergic to gluten and egg", {"gluten", "egg"}),
        ("no soy or peanuts", {"soy", "peanut"}),
        ("kiwi allergy", None),
        ("vegan dinner", None),
        ("i am allergic to milk and kiwi", None),
        ("allergic to shellfish", {"shellfish"}),
        ("tree nut free", {"tree_nut"}),
        ("no peanuts", {"peanut"}),
        ("egg fried rice", set()),
    ],
)
def test_restrictions(text, expected):
    assert exclusions(text) == expected
