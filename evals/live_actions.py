"""Opt-in semantic provider checks. Only synthetic context is sent to Gemini."""

import json
import os
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

from .audit import isolated
from .scenarios import fixture


def main():
    key = os.getenv("GEMINI_API_KEY") or dotenv_values(Path(".env")).get(
        "GEMINI_API_KEY"
    )
    if not key:
        raise RuntimeError("GEMINI_API_KEY missing")
    rows = []
    with (
        isolated() as (url, _, root),
        httpx.Client(
            base_url=url + "/api/v1/", headers={"X-Twiggy": "web"}, timeout=15
        ) as client,
    ):
        from backend import agent, auth
        from backend.db import engine

        assert engine.url.database.startswith("twiggy_eval_")
        agent.KEY = key
        for msg, tool, qty in [
            ("Could I possibly grab the second suggestion", "add_to_cart", 1),
            ("Would you kindly bump it up by two portions", "update_cart_item", 3),
            ("Please ditch that from my shopping list", "remove_from_cart", 0),
        ]:
            client.cookies.clear()
            client.cookies.set(auth.COOKIE, fixture())
            client.put(
                "profile",
                json={
                    "city": "Hyderabad",
                    "address": "QA",
                    "lat": 17.385,
                    "lng": 78.487,
                    "budget": 1000,
                },
            ).raise_for_status()
            if tool == "add_to_cart":
                picks = client.post("chat", json={"text": "dosa within ₹200"}).json()[
                    "picks"
                ]
                key_id = picks[1]["id"]
            else:
                key_id = "D0827"
                client.post(
                    "cart/items", json={"dish_id": key_id, "quantity": 1}
                ).raise_for_status()
            t = time.perf_counter()
            r = client.post("chat", json={"text": msg}).raise_for_status().json()
            ms = round((time.perf_counter() - t) * 1000)
            state = client.get("state").json()
            actual = {d["id"]: d["qty"] for d in state["items"]}
            ok = (
                r["trace"] == [tool]
                and actual == ({key_id: qty} if qty else {})
                and not state["pending"]
                and not state["orders"]
                and r["activity"]["objective"] == "verified"
            )
            row = {
                "message": msg,
                "mode": r["mode"],
                "ms": ms,
                "expected_tool": tool,
                "trace": r["trace"],
                "cart": actual,
                "passed": ok and r["mode"] in ("Gemini", "Gemini · " + agent.BACKUP),
            }
            print(row, flush=True)
            rows.append(row)
    (root / "evals/live-actions.json").write_text(
        json.dumps(rows, indent=2), encoding="utf8"
    )
    if not all(x["passed"] for x in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
