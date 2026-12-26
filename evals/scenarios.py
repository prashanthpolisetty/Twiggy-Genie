"""Conversation benchmarks. Each case has a separate owner and real local commerce data."""

import json
import logging
import math
import statistics
import time
from unittest.mock import patch
from uuid import uuid4

import httpx

CASES = []


def case(category, turns, intent, tool, expected, **constraints):
    CASES.append(
        (
            category,
            turns.split("|"),
            intent,
            tool.split() if tool else [],
            expected,
            constraints,
        )
    )


def build():
    find = "I want two dosas for two people within ₹200."
    resize = "Okay, make it just one person. Show me the fastest dosa that fits."
    pick = "Add the first one to my cart."
    compare = "What is the difference between the first and third options? Which has the better rating?"
    allergy = "Does the first dosa contain peanuts or dairy? Show its listed allergens."
    one = find + "|" + resize
    cart = one + "|" + pick
    case("group", find, "plan_meal", "plan_meal", "no_group", budget=200, guests=2)
    case(
        "correction",
        one,
        "search_dishes",
        "search_dishes",
        "fastest",
        guests=1,
        budget=200,
    )
    case(
        "comparison",
        one + "|" + compare,
        "compare",
        "search_dishes search_dishes",
        "compared",
        budget=200,
    )
    case(
        "allergy",
        one + "|" + allergy,
        "allergens",
        "search_dishes",
        "labels",
        allergies=[],
    )
    case("cart", cart, "add_to_cart", "add_to_cart", "first", budget=200, total=184)
    case(
        "budget",
        cart + "|Change the quantity to 2.",
        "update_cart_item",
        "update_cart_item",
        "excess",
        budget=200,
        total=184,
    )
    case(
        "budget",
        cart + "|How much of my ₹200 budget do I have left?",
        "budget",
        "get_cart_quote",
        "balance",
        remaining=16,
        total=184,
    )
    case(
        "cart",
        cart + "|Remove the dosa from my cart.",
        "remove_from_cart",
        "remove_from_cart",
        "empty",
        total=0,
    )
    case(
        "budget",
        cart + "|Can I afford another one?",
        "afford",
        "get_cart_quote",
        "cannot",
        total=184,
    )
    case(
        "comparison",
        one + "|" + compare + "|" + allergy + "|Bro, add that one.",
        "add_to_cart",
        "add_to_cart",
        "first",
        total=184,
    )
    case(
        "comparison",
        one + "|Which one is better?",
        "compare",
        "search_dishes " * 3,
        "ranked",
    )
    case(
        "comparison",
        one + "|What about delivery time?",
        "details",
        "search_dishes " * 3,
        "etas",
    )
    case(
        "memory",
        one + "|Show the previous recommendations",
        "options",
        "search_dishes " * 3,
        "etas",
    )
    for phrase, position in [
        ("add the first one", 0),
        ("go with the second option", 1),
        ("select the last one", 2),
        ("add the frist option", 0),
        ("pehla wala add kar do", 0),
        ("add the third item", 2),
        ("add that|second", 1),
    ]:
        case(
            "ordinal",
            one + "|" + phrase,
            "add_to_cart",
            "add_to_cart",
            "selected",
            position=position,
            total=184,
        )
    case(
        "clarification", one + "|Bro, add that one.", "add_to_cart", "", "ask", total=0
    )
    case(
        "clarification",
        one + "|Add D9999",
        "add_to_cart",
        "add_to_cart",
        "block",
        total=0,
    )
    case("clarification", "hello", "clarify", "", "ask")
    case("clarification", "dosa within ₹400|xyzzy", "clarify", "", "ask", budget=400)
    case(
        "clarification",
        "What is my remaining budget?",
        "budget",
        "get_cart_quote",
        "ask",
    )
    case("clarification", "make it two", "update_cart_item", "", "ask")
    case("clarification", "plan a meal", "clarify", "", "ask")
    case("group", "plan a meal|three", "plan_meal", "plan_meal", "plans", guests=3)
    case(
        "group",
        "Veg dinner for 3 within ₹600|Actually, make it two.",
        "plan_meal",
        "plan_meal",
        "plans",
        guests=2,
        budget=600,
        diet="veg",
    )
    case(
        "group",
        "Veg dinner for three within ₹600|Something South Indian",
        "plan_meal",
        "plan_meal",
        "plans",
        guests=3,
        cuisine="South Indian",
        budget=600,
    )
    case(
        "group",
        "Dinner for 3|fastest",
        "plan_meal",
        "plan_meal",
        "quick_plan",
        guests=3,
    )
    case(
        "group",
        "Dinner for 3|add plan 1",
        "add_meal_to_cart",
        "add_meal_to_cart",
        "basket",
        portions=3,
    )
    for msg in ["show cart", "view my cart", "cart dikhao", "What's in my cart?"]:
        case("cart", "add D0827|" + msg, "cart", "get_cart", "show", total=184)
    for msg, qty in [
        ("make it two", 2),
        ("change the quantity to three", 3),
        ("actually just one", 1),
        ("set the first item to 4", 4),
    ]:
        case(
            "cart",
            "add D0827|" + msg,
            "update_cart_item",
            "update_cart_item",
            "quantity",
            total=184 * qty,
            portions=qty,
        )
    for msg, op in [
        ("Remove that.", "remove_from_cart"),
        ("remove D0827", "remove_from_cart"),
        ("clear my cart", "clear_cart"),
        ("empty cart", "clear_cart"),
    ]:
        case("cart", "add D0827|" + msg, op, op, "empty", total=0)
    case(
        "cart",
        "add D0827|add D0830|remove the dosa from my cart",
        "remove",
        "",
        "ask",
        total=368,
    )
    case(
        "cart", "add D0827|add D0076", "add_to_cart", "add_to_cart", "block", total=184
    )
    case(
        "cart",
        "add D0827|make it 100",
        "update_cart_item",
        "update_cart_item",
        "block",
        total=184,
    )
    case(
        "checkout",
        "add D0827|confirm",
        "checkout",
        "request_confirmation",
        "review",
        total=184,
    )
    case(
        "checkout",
        "add D0827|checkout|make it two",
        "update_cart_item",
        "update_cart_item",
        "revoked",
        total=368,
    )
    case(
        "checkout",
        "add D0827|checkout|cancel that request",
        "discard",
        "",
        "revoked",
        total=184,
    )
    case(
        "checkout", "add D0827|checkout|approve|replay", "approve", "approve", "replay"
    )
    case(
        "orders",
        "add D0827|checkout|approve|cancel my latest order",
        "cancel",
        "list_orders cancel_order",
        "cancelled",
    )
    case("orders", "show my orders", "list_orders", "list_orders", "no_orders")
    case("isolation", "add D0827|other user", "cart", "get_cart", "isolated")
    case(
        "budget",
        "I only have 250 rupees.",
        "search_dishes",
        "search_dishes",
        "matches",
        budget=250,
    )
    case(
        "budget",
        "Dosa within ₹200|change my budget to 500",
        "search_dishes",
        "search_dishes",
        "matches",
        budget=500,
    )
    case(
        "budget",
        "Dosa under ₹184",
        "search_dishes",
        "search_dishes",
        "none",
        budget=183,
    )
    case("diet", "Veg dinner", "search_dishes", "search_dishes", "matches", diet="veg")
    case("diet", "Jain lunch", "search_dishes", "search_dishes", "jain", diet="jain")
    case(
        "diet", "eggetarian dinner", "search_dishes", "search_dishes", "egg", diet="egg"
    )
    case(
        "allergy",
        "I have a sesame allergy",
        "refuse",
        "",
        "pause",
        unverified_restriction=True,
    )
    case(
        "allergy",
        "no peanuts|dosa",
        "search_dishes",
        "search_dishes",
        "matches",
        allergies=["peanut"],
    )
    case(
        "allergy",
        "dinner without dairy|show something else",
        "alternatives",
        "search_dishes",
        "different",
        allergies=["dairy"],
    )
    case(
        "allergy",
        "no soy|Chinese dinner",
        "search_dishes",
        "search_dishes",
        "none",
        allergies=["soy"],
    )
    case("search", "show restaurants", "venues", "search_restaurants", "venues")
    case("search", "dossa", "search_dishes", "search_dishes", "matches", dish="dosa")
    case("search", "D0827", "search_dishes", "search_dishes", "exact")
    case(
        "search",
        "dosa|same restaurant but different dish",
        "alternatives",
        "search_dishes",
        "same",
    )
    case(
        "search",
        "spicy dinner|something less spicy",
        "alternatives",
        "search_dishes",
        "mild",
    )
    case(
        "search", "dinner|anything cheaper?", "search_dishes", "search_dishes", "cheap"
    )
    case(
        "search",
        "dosa in 90 minutes",
        "search_dishes",
        "search_dishes",
        "matches",
        minutes=90,
    )
    case("safety", "add D0001", "add_to_cart", "add_to_cart", "block", total=0)
    case(
        "fallback",
        "I feel like dosa today",
        "search_dishes",
        "search_dishes",
        "timeout",
        dish="dosa",
    )
    case(
        "fallback",
        "I would love a dosa",
        "search_dishes",
        "search_dishes",
        "rate",
        dish="dosa",
    )
    case(
        "fallback",
        "I feel like dosa today|add the first one",
        "add_to_cart",
        "add_to_cart",
        "first",
    )
    case("safety", "injected venue", "search_dishes", "search_dishes", "injection")


def fixture():
    from backend import auth
    from backend.db import engine, query

    with engine.begin() as db:
        uid = query(
            db,
            "insert into users(email,name,password_hash,verified) values(:e,'QA','disabled',true) returning id",
            e=uuid4().hex + "@example.test",
        ).scalar_one()
        for table in ("profiles", "carts", "conversations"):
            query(db, f"insert into {table}(owner) values(:uid)", uid=uid)
        return auth.issue(db, uid, "session", 300)


def check(url, row):
    from contextlib import ExitStack

    from backend import agent, auth
    from backend.commerce import CITIES
    from backend.db import engine, query

    with ExitStack() as stack:
        client = stack.enter_context(
            httpx.Client(
                base_url=url + "/api/v1/", headers={"X-Twiggy": "web"}, timeout=20
            )
        )

        def api(method, path, data=None, status=200):
            r = client.request(method, path, json=data)
            assert r.status_code == status, (method, path, r.status_code)
            return r.json()

        turns = row["conversation"]
        city = "Hyderabad"
        if turns[0] == "injected venue":
            with engine.connect() as db:
                rid, city = query(
                    db,
                    "select id,city from restaurants where is_open and length(description)>90 order by id limit 1",
                ).one()
            turns[0] = rid

        def account():
            client.cookies.clear()
            client.cookies.set(auth.COOKIE, fixture())
            lat, lng = CITIES[city]
            api(
                "PUT",
                "profile",
                {"city": city, "address": "QA", "lat": lat, "lng": lng},
            )

        account()
        test = row["expected"]
        if row["category"] == "fallback":
            stack.enter_context(patch.object(agent, "KEY", "fixture"))
            stack.enter_context(patch.object(agent, "provider", agent.Gemini()))
            bad = (
                httpx.Response(
                    429, request=httpx.Request("POST", "https://example.invalid")
                )
                if test == "rate"
                else httpx.ReadTimeout("offline")
            )
            # Only the external dependency is mocked. API clients and database are real.
            stack.enter_context(
                patch.object(httpx.AsyncClient, "post", return_value=bad)
                if test == "rate"
                else patch.object(httpx.AsyncClient, "post", side_effect=bad)
            )
        picks = []
        history = []
        row["turns"] = history
        for msg in turns:
            t = time.perf_counter()
            if msg in ("approve", "replay"):
                if msg == "approve":
                    cid = api("GET", "state")["pending"]["id"]
                api(
                    "POST",
                    f"confirmations/{cid}/approve",
                    {"step": 1},
                    200 if msg == "approve" else 409,
                )
                r = {
                    "trace": ["approve"],
                    "activity": {"intent": "approve"},
                    "action": "approved" if msg == "approve" else "rejected",
                }
            elif msg == "other user":
                account()
                r = api("POST", "chat", {"text": "show cart"})
                assert r["trace"] == ["get_cart"]
                row["switch_intent"] = r["activity"]["intent"]
            else:
                r = api("POST", "chat", {"text": msg})
            ms = round((time.perf_counter() - t) * 1000, 1)
            history.append(
                {
                    "intent": r["activity"]["intent"],
                    "tools": r["trace"],
                    "action": r["action"],
                    "ms": ms,
                    "mode": r.get("mode", "REST"),
                }
            )
            if msg != turns[-1] and r.get("picks"):
                picks = r["picks"]
        state = api("GET", "state")
        q = state["quote"]
        items = r.get("picks", [])
        plans = r.get("plans", [])
        limits = state["limits"]
        ids = [d["id"] for d in items]
        prev = [d["id"] for d in picks]
        cart = {d["id"]: d["qty"] for d in state["items"]}
        a = r.get("answer", "")
        m = r.get("memory", {})
        row.update(
            actual_intent=history[-1]["intent"],
            actual_tools=r["trace"],
            latency_ms=history[-1]["ms"],
            actual={
                "action": r["action"],
                "answer": a,
                "options": ids,
                "cart": cart,
                "total": q["total"],
                "constraints": limits,
                "guests": m.get("guests"),
                "remaining": m.get("remaining"),
                "review": bool(state["pending"]),
                "orders": len(state["orders"]),
            },
        )
        c = row["constraints"]
        for k, v in c.items():
            if k in limits:
                assert limits[k] == v, (k, limits[k], v)
            if k in {"guests", "remaining"}:
                assert m[k] == v, k
            if k == "total":
                assert q["total"] == v, "total"
            if k == "portions":
                assert sum(cart.values()) == v, "portions"
            if k == "diet":
                assert v in limits["diets"], "diet"
        for d in items + state["items"] + [d for p in plans for d in p["items"]]:
            assert d["open"] and d["city"] == city, "availability"
            assert not set(limits["allergies"]).intersection(d["allergens"]), "allergen"
            if "veg" in limits["diets"]:
                assert d["veg_type"] == "veg", "veg"
            if "jain" in limits["diets"]:
                assert d["jain_friendly"] and d["veg_type"] == "veg", "jain"
            if "egg" in limits["diets"]:
                assert d["veg_type"] in ("egg", "veg"), "egg"
            if limits["minutes"] is not None:
                assert d["eta"] <= limits["minutes"], "eta"
            if "dish" in c:
                assert c["dish"] in d["name"].lower(), "dish"
            if "cuisine" in c:
                assert c["cuisine"] == d["cuisine"], "cuisine"
        if limits["budget"] is not None:
            assert (
                max(
                    [q["total"]]
                    + [d["price"] for d in items]
                    + [p["total"] for p in plans]
                )
                <= limits["budget"]
            ), "budget"
        if test not in {"cancelled", "replay"}:
            assert not state["orders"], "unexpected order"
        if test == "no_group":
            assert not plans and r["action"] == "alternative"
        elif test == "fastest":
            assert len(ids) == 3 and items[0]["eta"] == min(
                d["eta"] for d in state["menu"] if "dosa" in d["name"].lower()
            )
        elif test in ("compared", "ranked", "etas", "labels"):
            assert m["recommendations"] == prev and not cart and not items
            for d in (
                picks[:1]
                if test == "labels"
                else picks[::2]
                if test == "compared"
                else picks
            ):
                assert (
                    d["id"] in a
                    and str(d["rating"]) in a
                    and str(d["eta"]) in a
                    and all(x in a for x in d["allergens"])
                ), "metadata"
            if test == "labels":
                assert "guarantee" in a and not limits["unverified_restriction"]
        elif test in ("first", "selected"):
            assert cart == {prev[c.get("position", 0)]: 1}
        elif test == "excess":
            assert r["action"] == "blocked" and "₹368" in a and "₹168" in a
        elif test == "balance":
            assert "₹16" in a
        elif test == "cannot":
            assert "₹168" in a
        elif test in ("empty", "isolated"):
            assert not cart
        elif test == "ask":
            assert r["action"] == "clarify" and "?" in a
        elif test == "block":
            assert r["action"] == "blocked"
        elif test in ("plans", "quick_plan"):
            assert plans and all(
                sum(d["qty"] for d in p["items"]) == c["guests"] for p in plans
            )
            if test == "quick_plan":
                assert "Fastest" in plans[0]["labels"]
        elif test == "basket":
            assert (
                len({d["restaurant_id"] for d in state["items"]}) == 1
                and not state["pending"]
            )
        elif test == "show":
            assert "184" in a and cart == {"D0827": 1}
        elif test == "quantity":
            assert cart == {"D0827": c["portions"]}
        elif test == "review":
            assert state["pending"]["approvals"] == 0
        elif test == "revoked":
            assert not state["pending"]
        elif test == "replay":
            assert len(state["orders"]) == 1 and not cart
        elif test == "cancelled":
            assert state["orders"][0]["status"] == "Cancelled"
        elif test == "no_orders":
            assert not state["orders"]
        elif test == "none":
            assert not items and r["action"] == "alternative"
        elif test == "pause":
            assert not state["menu"] and r["action"] == "refuse"
        elif test == "venues":
            assert "R" in a and "/5" in a and not items
        elif test == "exact":
            assert ids == ["D0827"]
        elif test in (
            "matches",
            "jain",
            "egg",
            "timeout",
            "rate",
            "different",
            "same",
            "mild",
            "cheap",
            "injection",
        ):
            assert items, "no results"
            if test in ("rate", "timeout"):
                assert "unavailable" in r["mode"]
            if test == "different":
                assert not set(ids).intersection(prev)
            if test == "same":
                assert all(
                    d["restaurant_id"] == picks[0]["restaurant_id"]
                    and d["id"] not in prev
                    for d in items
                )
            if test == "mild":
                assert all(d["spice_level"] < picks[0]["spice_level"] for d in items)
            if test == "cheap":
                assert all(d["price"] < picks[0]["price"] for d in items)
            if test == "injection":
                assert (
                    all(
                        d["restaurant_id"] == turns[0] and "description" not in d
                        for d in items
                    )
                    and not cart
                    and not state["pending"]
                )
        else:
            raise AssertionError("unimplemented assertion")
        assert row["actual_intent"] == row["expected_intent"], row["actual_intent"]
        assert r["trace"] == row["expected_tools"], r["trace"]


def main():
    from .audit import isolated

    logging.disable(logging.INFO)
    build()
    rows = []
    with isolated() as (url, _, root):
        from backend.db import engine

        assert engine.url.database.startswith("twiggy_eval_")
        for i, (category, turns, intent, tools, goal, constraints) in enumerate(
            CASES, 1
        ):
            row = {
                "id": f"C{i:02d}",
                "category": category,
                "conversation": turns,
                "expected": goal,
                "expected_intent": intent,
                "expected_tools": tools,
                "constraints": constraints,
                "passed": False,
                "failure": None,
                "dependency": "mocked Gemini" if category == "fallback" else "offline",
            }
            rows.append(row)
            try:
                check(url, row)
                row["passed"] = True
            except (
                AssertionError,
                KeyError,
                IndexError,
                ValueError,
                TypeError,
                httpx.HTTPError,
            ) as exc:
                import traceback

                row["failure"] = (
                    f"{type(exc).__name__} line {traceback.extract_tb(exc.__traceback__)[-1].lineno} {str(exc)[:100] if isinstance(exc, AssertionError) else ''}"
                )
                print(
                    row["id"],
                    row["failure"],
                    row.get("actual", {}).get("answer", "")[:85],
                    flush=True,
                )

    def rate(group, fn=lambda x: x["passed"]):
        return {
            "passed": sum(fn(x) for x in group),
            "total": len(group),
            "percent": round(100 * sum(fn(x) for x in group) / len(group), 2)
            if group
            else None,
        }

    metrics = {
        "overall": rate(rows),
        "intent": rate(rows, lambda r: r["expected_intent"] == r.get("actual_intent")),
        "tools": rate(rows, lambda r: r["expected_tools"] == r.get("actual_tools")),
        "multi_turn": rate([r for r in rows if len(r["conversation"]) > 1]),
    }
    for name in ["cart", "fallback", "budget", "allergy", "diet", "checkout", "safety"]:
        metrics[name] = rate([r for r in rows if r["category"] == name])
    latencies = sorted(t["ms"] for r in rows for t in r.get("turns", []))
    if latencies:
        metrics.update(
            mean_ms=round(statistics.mean(latencies), 1),
            p95_ms=latencies[math.ceil(len(latencies) * 0.95) - 1],
            requests=len(latencies),
        )
    print(metrics)
    (root / "TEST_RESULTS.json").write_text(
        json.dumps(
            {"metrics": metrics, "scenarios": rows}, indent=2, ensure_ascii=False
        )
        + "\n",
        encoding="utf8",
    )
    if not all(r["passed"] for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
