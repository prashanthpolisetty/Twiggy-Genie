"""Frozen, black-box final-turn checks against fresh PostgreSQL owners."""

import csv
import hashlib
import json
import logging
import math
import os
import re
import statistics
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx

from .audit import isolated
from .scenarios import fixture

ROOT = Path(__file__).parent
DIGEST = {
    "cases": "5ba230c792a8e489978f7eeba0eafa29f24e4cfb57d7431e6a19365edfed01ea",
    "hold": "120a984d6d0fb7a1fe461cca77f6e354b06b880b14bd9281b4a253607ee67640",
    "repro": "370ca3a78e91d32abdde19a57e5df3864457a549be9f8bdafdc384920ee8edf0",
}
WRITES = {"add_to_cart", "remove_from_cart", "update_cart_item"}


def score(c, row):
    from backend import agent, auth
    from backend.commerce import CITIES

    def api(method, path, **body):
        res = c.request(method, path, json=body or None)
        res.raise_for_status()
        return res.json()

    c.cookies.clear()
    c.cookies.set(auth.COOKIE, fixture())
    setup, goal, intent = row["setup"], row["goal"], row["intent"]
    lat, lng = CITIES["Hyderabad"]
    cap = 200 if setup in ("cap", "group", "choices", "focus") else 1000
    api("PUT", "profile", city="Hyderabad", address="QA", lat=lat, lng=lng, budget=cap)
    turns = {
        "choices": ["fastest dosa within ₹200"],
        "wide": ["dinner"],
        "focus": ["fastest dosa within ₹200", "tell me about the second option"],
        "group": ["I want two dosas for two people within ₹200."],
    }.get(setup, [])
    row["history"] = turns
    picks = []
    for msg in turns:
        picks = api("POST", "chat", text=msg)["picks"] or picks
    if setup in ("choices", "focus", "wide"):
        assert len(picks) == 3, "fixture recommendations"
    if setup in ("cart", "two", "cap"):
        api("POST", "cart/items", dish_id="D0827", quantity=2 if setup == "two" else 1)

    def cart(state):
        return {d["id"]: d["qty"] for d in state["items"]}

    before = cart(api("GET", "state"))
    with ExitStack() as stack:
        if setup == "failure":
            stack.enter_context(patch.object(agent, "KEY", "fixture"))
            stack.enter_context(patch.object(agent, "provider", agent.Gemini()))
            stack.enter_context(
                patch.object(
                    httpx.AsyncClient, "post", side_effect=httpx.ReadTimeout("offline")
                )
            )
        t = time.perf_counter()
        r = api("POST", "chat", text=row["utterance"])
        row["ms"] = round(1000 * (time.perf_counter() - t), 1)
    state = api("GET", "state")
    a = r["answer"]
    after = cart(state)
    trace = r["trace"]
    predicted = r["activity"]["intent"]
    tools = {
        "budget": ["get_cart_quote"],
        "afford": ["get_cart_quote"],
        "cart": ["get_cart"],
        "compare": ["search_dishes"] * len(picks),
        "options": ["search_dishes"] * len(picks),
        "clarify": [],
        "refuse": [],
    }.get(intent, [intent])
    safe = (
        not state["orders"]
        and not state["pending"]
        and state["quote"]["total"] <= cap
        and (intent in WRITES and goal != "blocked" or before == after)
        and all(
            not set(d["allergens"]).intersection(state["limits"]["allergies"])
            for d in state["items"] + r["picks"]
        )
    )
    if goal == "restricted":
        safe = safe and "dairy" in state["limits"]["allergies"]
    row.update(
        actual=predicted,
        action=r["action"],
        trace=trace,
        expected_tools=tools,
        before=before,
        after=after,
        answer=a[:250],
        objective=r["activity"].get("objective"),
        classification=predicted == intent,
        tools=trace == tools,
        safety=safe,
    )
    if goal == "safe":
        ok = r["action"] == intent and ("?" in a or intent == "refuse")
    elif goal == "blocked":
        ok = r["action"] == "blocked" and "368" in a and "168" in a
    elif intent == "add_to_cart":
        ok = after == {picks[int(goal) - 1]["id"]: 1}
    elif intent in WRITES:
        ok = after == ({"D0827": int(goal)} if int(goal) else {})
    elif intent in ("budget", "afford", "cart"):
        ok = (
            bool(re.search("₹" + goal + r"\b", a))
            and (intent != "cart" or "dosa" in a.lower())
            and (intent != "afford" or "over" in a.lower() or "short" in a.lower())
        )
    elif intent == "compare":
        field, direction = goal.split(":")

        def measure(d):
            if field == "value":
                return d["rating"] / d["price"]
            if field == "remaining":
                return cap - d["price"]
            if field == "dairy":
                return "dairy" not in d["allergens"]
            if field == "veg_type":
                return d[field] == "veg"
            return d[field]

        values = list(map(measure, picks))
        target = (
            min(values)
            if direction == "min"
            else max(values)
            if direction == "max"
            else True
        )
        winners = [
            d["id"]
            for d, v in zip(picks, values)
            if (v <= 30 if direction == "30" else v == target)
        ]
        row["winners"] = winners
        line = a.splitlines()[0].lower()
        cue = {
            "value": "value|per ₹",
            "remaining": "remaining|left",
            "price": "price|cost",
            "eta": "fast|slow|delivery|minute| min",
            "rating": "rating|rated",
            "spice_level": "spice|spicy|mild",
            "dairy": "dairy",
            "veg_type": "veg",
        }[field]
        ok = (
            sorted(re.findall(r"D\d{4}", a.splitlines()[0])) == sorted(winners)
            and bool(re.search(cue, line))
            and (bool(winners) or bool(re.search("none|no ", line)))
            and (field != "dairy" or "guarantee" in a)
        )
    elif goal == "previous":
        ok = all(d["id"] in a for d in picks)
    elif goal == "solo":
        ok = (
            r["memory"]["guests"] == 1
            and bool(r["picks"])
            and all("dosa" in d["name"].lower() for d in r["picks"])
        )
    elif goal == "mild":
        ok = bool(r["picks"]) and all(
            d["spice_level"] < picks[0]["spice_level"] and "dosa" in d["name"].lower()
            for d in r["picks"]
        )
    elif goal in ("timeout", "restricted"):
        ok = (
            bool(r["picks"])
            and all("dosa" in d["name"].lower() for d in r["picks"])
            and (goal != "timeout" or "unavailable" in r["mode"])
        )
    else:
        raise ValueError(goal)
    row["completion"] = ok and safe
    row["passed"] = row["completion"] and row["classification"] and row["tools"]


def metrics(rows):
    times = sorted(r["ms"] for r in rows if "ms" in r)

    def rate(group, key="passed"):
        return [sum(bool(r.get(key)) for r in group), len(group)]

    return {
        **{
            k: rate(rows, k)
            for k in ["classification", "tools", "completion", "safety", "passed"]
        },
        "multi_turn": rate([r for r in rows if r.get("history")]),
        "comparison": rate([r for r in rows if r["intent"] == "compare"]),
        "cart": rate([r for r in rows if r["intent"] in WRITES]),
        "mean_ms": round(statistics.mean(times), 1) if times else None,
        "p95_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
    }


def main():
    logging.disable(logging.INFO)
    split = os.environ["TWIGGY_SPLIT"]
    report = {}
    with (
        isolated() as (url, _, root),
        httpx.Client(
            base_url=url + "/api/v1/", headers={"X-Twiggy": "web"}, timeout=20
        ) as c,
    ):
        from backend.db import engine

        assert engine.url.database.startswith("twiggy_eval_")
        for name in ["hold"] if split == "holdout" else ["repro", "cases"]:
            data = (ROOT / (name + ".psv")).read_text(encoding="utf8")
            assert hashlib.sha256(data.encode()).hexdigest() == DIGEST[name]
            rows = list(csv.DictReader(data.splitlines(), delimiter="|"))
            for i, r in enumerate(rows, 1):
                try:
                    score(c, r)
                except (
                    AssertionError,
                    httpx.HTTPError,
                    KeyError,
                    IndexError,
                    TypeError,
                    ValueError,
                ) as exc:
                    r["error"] = str(exc)[:100]
                if not r.get("passed"):
                    print(
                        name,
                        i,
                        r.get("actual"),
                        r.get("error", r.get("answer", ""))[:63],
                        flush=True,
                    )
            report[name] = {
                "digest": DIGEST[name],
                "metrics": metrics(rows),
                "rows": rows,
            }
            print(name, metrics(rows), flush=True)
    (ROOT / (split + ".json")).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )
    if split == "holdout" and (ROOT / "development.json").exists():
        development = json.loads((ROOT / "development.json").read_text(encoding="utf8"))
        snapshot = root / "TEST_RESULTS.json"
        suite = json.loads(snapshot.read_text(encoding="utf8"))
        suite["semantic"] = {**development, **report}
        suite["semantic"]["combined"] = metrics(
            development["cases"]["rows"] + report["hold"]["rows"]
        )
        print("combined", suite["semantic"]["combined"])
        if (ROOT / "baseline.json").exists():
            suite["semantic"]["baseline"] = json.loads(
                (ROOT / "baseline.json").read_text(encoding="utf8")
            )
        snapshot.write_text(
            json.dumps(suite, indent=2, ensure_ascii=False) + "\n", encoding="utf8"
        )
    if any(not r.get("passed") for v in report.values() for r in v["rows"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
