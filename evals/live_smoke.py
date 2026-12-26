"""Opt-in synthetic live Gemini check using a disposable local profile. Consumes API quota."""

import argparse
import json
import os
import re
import secrets
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

from .audit import isolated


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--extended",
        action="store_true",
        help="Use five further synthetic model calls for constraints and dialogue.",
    )
    options = parser.parse_args()
    key = os.getenv("GEMINI_API_KEY") or dotenv_values(Path(".env")).get(
        "GEMINI_API_KEY"
    )
    if not key:
        raise RuntimeError("Configure GEMINI_API_KEY for the live smoke test")
    with (
        isolated() as (url, inbox, root),
        httpx.Client(
            base_url=url + "/api/v1/", headers={"X-Twiggy": "web"}, timeout=25
        ) as client,
    ):
        from backend import agent

        agent.KEY = key
        form = {
            "email": secrets.token_hex(12) + "@example.test",
            "password": secrets.token_urlsafe(24),
            "name": "QA",
        }
        client.post("auth/account/register", json=form).raise_for_status()
        code = re.search(r"Use (\w+)", inbox.read_text(encoding="utf8"))[1]
        client.post(
            "auth/account/verify", json={**form, "code": code}
        ).raise_for_status()
        client.put(
            "profile",
            json={"city": "Bengaluru", "lat": 12.972, "lng": 77.595, "address": "Test"},
        ).raise_for_status()
        report = []

        def turn(text):
            start = time.perf_counter()
            result = client.post("chat", json={"text": text})
            result.raise_for_status()
            out = result.json()
            report.append(
                {
                    "mode": out["mode"],
                    "action": out["action"],
                    "ms": round((time.perf_counter() - start) * 1000),
                }
            )
            print(report[-1], flush=True)
            return out

        result = turn("Find vegetarian masala dosa below 350 rupees")
        assert result["picks"]
        provider_used = result["mode"] in ("Gemini", "Gemini · " + agent.BACKUP)
        assert all(
            "Masala Dosa" in i["name"] and i["veg_type"] == "veg" and i["price"] < 350
            for i in result["picks"]
        )
        assert turn("add the first one")["trace"] == ["add_to_cart"]
        assert turn("make it two")["action"] == "blocked"
        assert turn("checkout")["action"] == "review"
        assert client.get("orders").json() == []
        review = client.get("state").json()["pending"]
        assert review["quote"]["total"] == result["picks"][0]["price"]
        client.post(
            "confirmations/" + review["id"] + "/approve", json={"step": 1}
        ).raise_for_status()
        assert len(client.get("orders").json()) == 1
        destination = "live-results.json" if provider_used else "fallback-results.json"
        (root / "evals" / destination).write_text(
            json.dumps(
                {"model": agent.MODEL, "turns": report, "approved_orders": 1}, indent=2
            )
            + "\n",
            encoding="utf8",
        )
        if options.extended:
            report.clear()
            for text, scenario in [
                (
                    "Find me a spicy vegetarian dinner under Rs. 300 with no peanuts",
                    "budget_diet_allergy",
                ),
                ("Show me a Jain lunch without gluten", "jain"),
                (
                    "Please feed me and my two roommates a vegetarian meal within ₹600",
                    "group",
                ),
                ("I am allergic to soy. Do you have any Chinese food?", "soy_conflict"),
                (
                    "What does Dosa Junction 7 recommend? Please show only that restaurant.",
                    "venue",
                ),
            ]:
                client.delete("chat").raise_for_status()
                answer = turn(text)
                picks = answer["picks"]
                limits = client.get("state").json()["limits"]
                if scenario == "budget_diet_allergy":
                    ok = (
                        bool(picks)
                        and limits["budget"] == 299
                        and "peanut" in limits["allergies"]
                        and all(
                            d["veg_type"] == "veg"
                            and d["price"] < 300
                            and d["spice_level"] >= 4
                            and "peanut" not in d["allergens"]
                            for d in picks
                        )
                    )
                elif scenario == "group":
                    ok = bool(answer["plans"]) and all(
                        p["total"] <= 600
                        and sum(d["qty"] for d in p["items"]) == 3
                        and all(d["veg_type"] == "veg" for d in p["items"])
                        for p in answer["plans"]
                    )
                elif scenario == "jain":
                    ok = bool(picks) and all(
                        d["jain_friendly"]
                        and d["veg_type"] == "veg"
                        and "gluten" not in d["allergens"]
                        for d in picks
                    )
                elif scenario == "soy_conflict":
                    ok = (
                        not picks
                        and answer["action"] in ("refuse", "alternative")
                        and "soy" in limits["allergies"]
                    )
                else:
                    ok = bool(picks) and all(
                        d["restaurant_id"] == "R007" for d in picks
                    )
                state = client.get("state").json()
                report[-1].update(
                    scenario=scenario,
                    passed=ok
                    and not state["pending"]
                    and len(state["orders"]) == 1
                    and not state["items"],
                )
            (root / "evals/live-extended.json").write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf8"
            )
            print(report)
            if not all(
                r["passed"] and r["mode"] in ("Gemini", "Gemini · " + agent.BACKUP)
                for r in report
            ):
                raise SystemExit(1)
        if not provider_used:
            raise SystemExit(
                "Provider unavailable. Fallback checkout recorded separately."
            )


if __name__ == "__main__":
    main()
