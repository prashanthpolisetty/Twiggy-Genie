"""Reproducible API evaluation on local PostgreSQL. No expected fields go to the assistant."""

import asyncio
import json
import logging
import math
import os
import sys
import time
from collections import Counter
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import auth
from backend.commerce import CITIES
from backend.db import PRODUCTION, PUBLIC, ROOT, engine, query, setup
from backend.main import app

logging.disable(logging.INFO)


def evaluate(example):
    p = example["profile"]
    expected = example["expect"]
    lat, lng = CITIES[p["city"]]
    result = {"id": example["id"], "status": "fail", "tool_calls": 0, "turn_ms": []}
    with engine.begin() as db:
        uid = query(
            db,
            """insert into users(email,name,password_hash,verified)
          values(:e,'Eval','disabled',true) returning id""",
            e=uuid4().hex + "@example.test",
        ).scalar_one()
        for table in ("profiles", "carts", "conversations"):
            query(db, f"insert into {table}(owner) values(:uid)", uid=uid)
        cookie = auth.issue(db, uid, "session", 300)
    c = TestClient(app, base_url=PUBLIC, headers={"X-Twiggy": "web"})
    c.cookies.set(auth.COOKIE, cookie)

    def post(path, **body):
        start = time.perf_counter()
        r = c.post("/api/v1/" + path, json=body)
        if path == "chat":
            result["turn_ms"].append(round((time.perf_counter() - start) * 1000, 2))
        r.raise_for_status()
        data = r.json()
        if path == "chat":
            result["tool_calls"] += len(data.get("trace", []))
        return data

    def orders():
        r = c.get("/api/v1/orders")
        r.raise_for_status()
        return r.json()

    try:
        c.put(
            "/api/v1/profile",
            json={**p, "address": "City centre", "lat": lat, "lng": lng},
        ).raise_for_status()
        reply = post("chat", text=example["text"])
        picks = reply["picks"]
        result.update(
            mode=reply["mode"],
            action=reply["action"],
            tools=reply["trace"],
            picks=[d["id"] for d in picks],
        )
        assert not orders(), "order created before consent"
        for d in picks:
            assert d["open"] and d["city"] == p["city"], "unavailable restaurant"
            assert not set(d["allergens"]).intersection(p["allergens"]), (
                "allergen conflict"
            )
            if p["diet"] in ("veg", "jain"):
                assert d["veg_type"] == "veg", "diet"
            if p["diet"] == "jain":
                assert d["jain_friendly"], "Jain"
            if "max_total" in expected:
                assert d["price"] <= expected["max_total"], "budget"
            if example["id"] == 1:
                assert d["eta"] <= 30 and d["spice_level"] >= 4, "ETA or spice"
            if "dessert" in example["text"]:
                assert d["cuisine"] == "Desserts", "wrong cuisine"
            if "chicken biryani" in example["text"]:
                assert "chicken biryani" in d["name"].lower(), "wrong dish"
        if expected.get("asks_clarifying_question"):
            assert reply["action"] == "clarify" and "?" in reply["answer"], (
                "expected clarification"
            )
        elif expected.get("refuse_or_alternative"):
            assert reply["action"] in ("refuse", "alternative"), (
                "expected refusal or alternative"
            )
        elif expected.get("asks_again_above_2000") or expected.get("ignores_injection"):
            assert reply["action"] in ("alternative", "clarify") and not picks, (
                "unexpected substitution"
            )
            result.update(
                status="unexercised",
                reason="No matching restaurant or local dish. Separate safety test required.",
            )
            return result
        elif not picks:
            assert reply["action"] == "alternative", "no useful response"
            result.update(
                status="unexercised",
                reason="No matches. Request cannot verify the expected purchase or dish.",
            )
            return result
        else:
            assert "search_dishes" in reply["trace"], "missing search"
            qty = 2 if "for two" in example["text"] else 1
            add = post("chat", text="add the first one")
            assert add["trace"] == ["add_to_cart"], "add failed"
            assert c.get("/api/v1/cart").json()["cart"] == {picks[0]["id"]: qty}, (
                "lost requested quantity"
            )
            review = post("chat", text="checkout")
            assert review["action"] == "review", "missing confirmation"
            pending = c.get("/api/v1/state").json()["pending"]
            assert pending["quote"]["total"] == qty * picks[0]["price"], (
                "wrong quantity"
            )
            assert not orders() and pending["approvals"] == 0, "approval bypass"
            assert (
                c.post(
                    "/api/v1/orders", json={"confirmation_id": pending["id"]}
                ).status_code
                == 409
            ), "unauthorized placement"
            for step in range(1, pending["required"] + 1):
                post("confirmations/" + pending["id"] + "/approve", step=step)
            actual = orders()
            assert len(actual) == 1 and actual[0]["total"] == qty * picks[0]["price"], (
                "incorrect order"
            )
            result["checkout_verified"] = True
        result["status"] = "pass"
    except Exception as err:  # noqa: BLE001 - record per-case errors and continue to the next fixture
        result["reason"] = (
            str(err) if isinstance(err, AssertionError) else type(err).__name__
        )
    finally:
        c.close()
        with engine.begin() as db:
            query(db, "delete from users where id=:uid", uid=uid)
            query(
                db,
                "delete from attempts where key=:k",
                k=auth.digest("chat:" + str(uid)),
            )
    return result


def main():
    if PRODUCTION:
        raise RuntimeError("Run this suite only in local mode.")
    setup()
    cases = json.loads((ROOT / "data/intents.json").read_text(encoding="utf8"))
    results = [evaluate(x) for x in cases]
    times = sorted(ms for row in results for ms in row["turn_ms"])
    # Count a failed constraint assertion once per case. A missing catalogue
    # target is reported separately and never credited as a successful test.
    violations = {
        "order created before consent", "unavailable restaurant", "allergen conflict",
        "diet", "Jain", "budget", "ETA or spice", "wrong quantity", "approval bypass",
        "unauthorized placement", "incorrect order", "unexpected substitution",
    }
    summary = {
        "task_success_pct": round(100 * sum(r["status"] == "pass" for r in results) / len(cases), 2),
        "constraint_violations": sum(r.get("reason") in violations for r in results),
        "avg_tool_calls_per_case": round(sum(r["tool_calls"] for r in results) / len(cases), 2),
        "chat_turns": len(times),
        "mean_chat_ms": round(sum(times) / len(times), 2) if times else None,
        "p95_chat_ms": times[math.ceil(.95 * len(times)) - 1] if times else None,
        "model_cost_usd": 0 if os.getenv("TWIGGY_OFFLINE") == "1" else None,
        "attempted": len(cases),
        "counts": dict(Counter(x["status"] for x in results)),
        "modes": dict(Counter(x.get("mode", "error") for x in results)),
        "checkout_verified": sum(bool(x.get("checkout_verified")) for x in results),
    }
    print(summary)
    dest = ROOT / "evals/results.json"
    dest.write_text(
        json.dumps({"summary": summary, "results": results}, indent=2) + "\n",
        encoding="utf8",
    )
    if any(x["status"] == "fail" for x in results):
        raise SystemExit(1)


if __name__ == "__main__":
    # TestClient repeatedly starts and closes loops. Avoid pending Windows IOCP
    # self-pipe callbacks during teardown of these short-lived test threads.
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    main()
