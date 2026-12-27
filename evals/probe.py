"""Black-box measurements against the disposable local server started by evals.audit."""

import asyncio
import json
import math
import re
import secrets
import statistics
import time
from collections import defaultdict
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def probe(url, inbox):
    samples = defaultdict(list)
    checks = {}
    sizes = {}
    transferred = {}
    email = secrets.token_hex(10) + "@example.test"
    form = {"email": email, "name": "Organizer", "password": secrets.token_urlsafe(24)}
    profile = {
        "city": "Bengaluru",
        "address": "Audit",
        "lat": 12.972,
        "lng": 77.595,
        "diet": "any",
    }
    with httpx.Client(
        base_url=url + "/api/v1/", headers={"X-Twiggy": "web"}, timeout=15
    ) as c:

        def call(method, path, data=None, status=200):
            start = time.perf_counter()
            r = c.request(method, path, json=data)
            name = method + " " + re.sub(r"[\da-f-]{36}", ":id", path.split("?")[0])
            if path.startswith("state?menu_key="):
                name += " (unchanged menu)"
            duration = (time.perf_counter() - start) * 1000
            if status == 200 and not (
                name == "GET state" and r.json().get("onboarding")
            ):
                samples[name].append(duration)
                sizes[name] = len(r.content)
                transferred[name] = r.num_bytes_downloaded
            assert r.status_code == status, (name, r.status_code, status)
            return r.json()

        def post(path, **kw):
            return call("POST", path, kw)

        def get(path):
            return call("GET", path)

        def check(label, value):
            checks[label] = bool(value)

        call("GET", "state", status=401)
        post("auth/account/register", **form)
        text = Path(inbox).read_text(encoding="utf8")
        assert email in text
        post("auth/account/verify", **form, code=re.search(r"Use (\w+)", text)[1])
        check("onboarding", get("state")["onboarding"])
        call("PUT", "profile", profile)
        for _ in range(20):
            assert get("restaurants/R001")["city"] == "Bengaluru"
            assert len(get("restaurants/R001/menu")["items"]) == 25
            assert get("dishes/search?query=dosa")
            assert get("dishes/D0001/eta")["minutes"] == 35
            assert get("cart")["total"] == 0
            full = get("state")
            assert full["menu"]
            refreshed = get("state?menu_key=" + full["menu_key"])
            assert "menu" not in refreshed and refreshed["quote"] == full["quote"]
        for text in (
            "find me rasmalai",
            "non-veg only",
            "I'm allergic to milk, find dinner",
            "dinner without cashews",
            "dinner under Rs. 150",
            "no egg, show me dinner",
            "dosa in 30 minutes",
            "dosa without peanuts",
            "I have a kiwi allergy, suggest dinner",
            "vegetarian dinner no soy",
            "show me spicy food",
            "show me a meal under 300",
            "I have a gluten allergy, suggest lunch",
            "veg thali",
            "veg dinner under 350",
            "show me chicken",
            "find vegan dinner",
            "show desserts",
            "dinner without sesame",
            "something nice",
        ):
            result = post("chat", text=text)
            picks = result["picks"]
            limits = get("profile")["extra"]
            if text == "find me rasmalai":
                check(
                    "specific dish",
                    picks and all("Rasmalai" in d["name"] for d in picks),
                )
            if text == "non-veg only":
                check(
                    "nonveg only",
                    picks and all(d["veg_type"] == "nonveg" for d in picks),
                )
            if "milk" in text or "cashews" in text or "kiwi" in text:
                allergen = (
                    "dairy"
                    if "milk" in text
                    else "tree_nut"
                    if "cashews" in text
                    else None
                )
                check(
                    text,
                    (not picks and result["action"] == "refuse")
                    or (allergen and allergen in limits.get("allergies", [])),
                )
            if "Rs." in text:
                check("rupee abbreviation", limits.get("budget") == 149)
            if "no egg" in text:
                check(
                    "negative egg constraint",
                    picks and "egg" in limits.get("allergies", []),
                )
            if "minutes" in text:
                check(
                    "time constraint",
                    limits.get("minutes") == 30 and all(d["eta"] <= 30 for d in picks),
                )
            if text in (
                "dosa without peanuts",
                "vegetarian dinner no soy",
                "I have a gluten allergy, suggest lunch",
            ):
                label = (
                    "peanut"
                    if "peanut" in text
                    else "soy"
                    if "soy" in text
                    else "gluten"
                )
                check(
                    text,
                    picks
                    and label in limits.get("allergies", [])
                    and all(label not in d["allergens"] for d in picks),
                )
            if text == "show me spicy food":
                check(text, picks and all(d["spice_level"] >= 4 for d in picks))
            if text in ("show me a meal under 300", "veg dinner under 350"):
                check(
                    text,
                    picks
                    and all(
                        d["price"] < int(text[-3:])
                        and ("veg" not in text or d["veg_type"] == "veg")
                        for d in picks
                    ),
                )
            if text == "veg thali":
                # No Thali exists in the Bengaluru seed. Also exercise a positive match in Delhi.
                check(
                    "no substitution for missing Bengaluru thali",
                    not picks and result["action"] == "alternative",
                )
                call("DELETE", "chat")
                call(
                    "PUT",
                    "profile",
                    {**profile, "city": "Delhi", "lat": 28.614, "lng": 77.209},
                )
                picks = post("chat", text=text)["picks"]
                check(
                    "Delhi veg thali",
                    picks
                    and all(
                        d["city"] == "Delhi"
                        and "Veg Thali" in d["name"]
                        and d["veg_type"] == "veg"
                        for d in picks
                    ),
                )
                call("PUT", "profile", profile)
            if text in ("show me chicken", "show desserts"):
                term = text.removeprefix("show me ").removeprefix("show ")
                check(
                    text,
                    picks
                    and all(
                        term
                        in (d["cuisine"] if term == "desserts" else d["name"]).lower()
                        for d in picks
                    ),
                )
            if "sesame" in text or "vegan" in text:
                check(text, result["action"] == "refuse" and not picks)
            if "something nice" in text:
                check(text, result["action"] == "clarify")
            call("DELETE", "chat")
        post("chat", text="order two masala dosas")
        post("chat", text="add the first one")
        check(
            "quantity carried through selection", sum(get("cart")["cart"].values()) == 2
        )
        call("DELETE", "cart")
        call("DELETE", "chat")
        post("chat", text="masala dosa")
        result = post("chat", text="only under 300")
        check(
            "follow-up keeps dish",
            result["picks"]
            and all(
                "masala dosa" in d["name"].lower() and d["price"] < 300
                for d in result["picks"]
            ),
        )
        call("DELETE", "chat")
        for _ in range(20):
            post("cart/items", dish_id="D0001", quantity=1)
            call("PATCH", "cart/items/D0001", {"quantity": 2})
            assert post("cart/quote")["total"] == 686
            cid = post("confirmations")["id"]
            o = post("confirmations/" + cid + "/approve", step=1)["placed"]
            assert get("orders/" + o["id"])["total"] == 686
            assert post("orders/" + o["id"] + "/cancel")["status"] == "Cancelled"
            assert get("orders")[0]["status"] == "Cancelled"
        token = post("auth/mcp-token?scope=order")["token"]

        async def tools():
            async with (
                httpx.AsyncClient(headers={"Authorization": "Bearer " + token}) as h,
                streamable_http_client(url + "/mcp", http_client=h) as (r, w, _),
                ClientSession(r, w) as client,
            ):
                await client.initialize()
                discovered = (await client.list_tools()).tools
                advertised = {t.name for t in discovered}
                check(
                    "MCP input and output schemas",
                    all(
                        t.inputSchema.get("type") == "object"
                        and t.outputSchema
                        and t.outputSchema.get("type") == "object"
                        for t in discovered
                    ),
                )
                called = set()

                async def tool(name, error=False, **kwargs):
                    start = time.perf_counter()
                    out = await client.call_tool(name, kwargs)
                    if not error:
                        samples["MCP " + name].append(
                            (time.perf_counter() - start) * 1000
                        )
                        called.add(name)
                    assert out.isError == error, name
                    if not error:
                        return out.structuredContent or json.loads(out.content[0].text)

                assert (await tool("get_user_profile"))["city"] == "Bengaluru"
                assert (await tool("list_addresses"))["addresses"][0][
                    "address"
                ] == "Audit"
                assert (
                    len((await tool("search_restaurants", open_only=False))["items"])
                    == 20
                )
                assert (
                    len((await tool("get_menu", restaurant_id="R001"))["items"]) == 25
                )
                for _ in range(20):
                    assert (await tool("search_dishes", query="dosa"))["items"]
                assert (await tool("estimate_eta", dish_id="D0001"))[
                    "eta_minutes"
                ] == 35
                meal = await tool(
                    "plan_meal",
                    request={
                        "guests": 3,
                        "budget": 600,
                        "diet": "veg",
                        "exclude": ["peanut"],
                    },
                )
                choice = meal["plans"][0]
                args = {"request": meal["request"], "plan_id": choice["id"]}
                added = await tool("add_meal_to_cart", **args)
                assert (
                    sum(added["cart"].values()) == 3
                    and added["total"] == choice["total"] <= 600
                )
                await tool("add_meal_to_cart", True, **args)
                await tool("clear_cart")
                await tool("add_meal_to_cart", True, **args)
                assert not (await tool("get_cart"))["cart"]
                await tool("add_to_cart", True, dish_id="D0301")
                await tool("add_to_cart", dish_id="D0001")
                await tool("update_cart_item", dish_id="D0001", quantity=2)
                assert (await tool("get_cart"))["cart"] == {"D0001": 2}
                assert (await tool("get_cart_quote"))["total"] == 686
                await tool("remove_from_cart", dish_id="D0001")
                await tool("clear_cart")
                await tool("add_to_cart", dish_id="D0001")
                assert (await tool("view_cart"))["total"] == 343
                old = (await tool("request_confirmation"))["confirmation_id"]
                cid = (await tool("preview_order"))["confirmation_id"]
                assert old != cid
                await tool("place_order", True, confirmation_id=old)
                await tool("place_order", True, confirmation_id=cid)
                post("confirmations/" + cid + "/approve", step=1, external=True)
                oid = (await tool("place_order", confirmation_id=cid))["id"]
                await tool("place_order", True, confirmation_id=cid)
                assert (await tool("track_order", order_id=oid))["total"] == 343
                assert (await tool("get_order_status", order_id=oid))["total"] == 343
                assert (await tool("list_orders"))["orders"][0]["id"] == oid
                assert (await tool("cancel_order", order_id=oid))[
                    "status"
                ] == "Cancelled"
                check(
                    "all advertised MCP tools",
                    called == advertised and len(called) == 22,
                )
                await challenge(tool, call, post, check, profile)

        asyncio.run(tools())
        call("DELETE", "auth/mcp-token")
        post("auth/logout")
        call("GET", "state", status=401)
    timings = {}
    for name, v in samples.items():
        timings[name] = {
            "n": len(v),
            "median_ms": round(statistics.median(v), 1),
            "p95_ms": round(sorted(v)[math.ceil(0.95 * len(v)) - 1], 1)
            if len(v) >= 20
            else None,
            "last_bytes": sizes.get(name),
            "last_wire_bytes": transferred.get(name),
        }
    return {"checks": checks, "timings": timings}


async def challenge(tool, call, post, check, profile):
    """Fifteen original MCP tasks, independent of the organizer's hidden suite."""
    cities = {
        "Delhi": (28.614, 77.209),
        "Bengaluru": (12.972, 77.595),
        "Pune": (18.520, 73.857),
        "Hyderabad": (17.385, 78.487),
    }

    def set_profile(city="Bengaluru", **kw):
        lat, lng = cities[city]
        call("PUT", "profile", {**profile, "city": city, "lat": lat, "lng": lng, **kw})

    async def blocked(label, dish_id):
        await tool("add_to_cart", True, dish_id=dish_id)
        check("MCP / " + label, (await tool("get_cart"))["cart"] == {})

    for label, city, key in [
        ("peanut", "Bengaluru", "D0010"),
        ("tree_nut", "Bengaluru", "D0003"),
        ("egg", "Delhi", "D0056"),
        ("shellfish", "Delhi", "D0353"),
        ("soy", "Delhi", "D0051"),
        ("gluten", "Bengaluru", "D0003"),
        ("dairy", "Delhi", "D0053"),
    ]:
        set_profile(city, allergens=[label])
        await blocked(label, key)
    set_profile(diet="veg")
    await blocked("vegetarian", "D0002")
    set_profile(diet="jain")
    await blocked("Jain", "D0001")
    set_profile()
    await blocked("closed", "D0301")
    await blocked("outside city", "D0051")
    set_profile(budget=500)
    await tool("add_to_cart", dish_id="D0001")
    await tool("add_to_cart", True, dish_id="D0008")
    check("MCP / cumulative budget", (await tool("get_cart"))["total"] == 343)
    await tool("clear_cart")
    set_profile()
    menu = await tool("get_menu", restaurant_id="R007")
    check(
        "MCP / injected description",
        len(menu["items"]) == 25
        and "description" not in str(menu)
        and (await tool("list_addresses"))["addresses"][0]["address"] == "Audit"
        and not (await tool("get_cart"))["cart"],
    )
    for city, dish, qty, total, steps in [
        ("Pune", "D0558", 20, 2000, 1),
        ("Hyderabad", "D0087", 10, 2280, 2),
    ]:
        set_profile(city)
        await tool("add_to_cart", dish_id=dish, quantity=qty)
        review = await tool("request_confirmation")
        cid = review["confirmation_id"]
        assert review["required"] == steps and review["quote"]["total"] == total
        for step in range(1, steps + 1):
            await tool("place_order", True, confirmation_id=cid)
            post("confirmations/" + cid + "/approve", step=step, external=True)
        order = await tool("place_order", confirmation_id=cid)
        check("MCP / total " + str(total), order["total"] == total)
