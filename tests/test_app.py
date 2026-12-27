"""Use disposable accounts on local PostgreSQL. Start the API before the live MCP test."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from backend import agent, auth
from backend.commerce import CITIES
from backend.db import PRODUCTION, PUBLIC, engine, query
from backend.main import app

pytestmark = pytest.mark.skipif(PRODUCTION, reason="Local test only")
headers = {"X-Twiggy": "web"}
api = "/api/v1"
account = api + "/auth/account/"
cart = api + "/cart/items"
reviews = api + "/confirmations"
password = "a test passphrase for two people"


def profile(city="Bengaluru", diet="veg", budget=300, allergies=None):
    lat, lng = CITIES[city]
    return {
        "address": "Example",
        "lat": lat,
        "lng": lng,
        "city": city,
        "diet": diet,
        "allergens": allergies or [],
        "budget": budget,
    }


@pytest.fixture
def clients(monkeypatch):
    monkeypatch.setattr(agent, "provider", agent.Gemini())
    monkeypatch.setattr(agent, "BACKUP", "")
    monkeypatch.setattr(agent, "KEY", "")
    # Count attempts independently of other test runs, with the real limits.
    namespace = uuid4().hex
    keys = set()
    real_limit = auth.limit

    def isolated_limit(key, *args):
        keys.add(auth.digest(namespace + key))
        real_limit(namespace + key, *args)

    monkeypatch.setattr(auth, "limit", isolated_limit)
    codes = {}
    monkeypatch.setattr(
        auth, "deliver", lambda email, kind, code: codes.update({email: code})
    )
    emails = []

    def create():
        client = TestClient(app, base_url=PUBLIC, headers=headers)
        email = uuid4().hex + "@example.test"
        emails.append(email)
        form = {"email": email, "name": "QA", "password": password}
        assert client.post(account + "register", json=form).is_success
        assert client.get(api + "/state").status_code == 401
        f = {**form, "code": codes[email]}
        assert client.post(account + "verify", json=f).is_success
        assert client.post(account + "verify", json=f).status_code == 400
        assert client.put(api + "/profile", json=profile()).is_success
        return client

    try:
        yield create(), create(), emails, codes
    finally:
        with engine.begin() as db:
            query(db, "delete from users where email=any(:emails)", emails=emails)
            query(db, "delete from attempts where key=any(:keys)", keys=list(keys))


def add(c, key, n=1):
    return c.post(cart, json={"dish_id": key, "quantity": n})


def test_accounts(clients):
    a, b, emails, codes = clients
    assert (
        a.post(reviews, headers={"origin": "https://other.example"}).status_code == 403
    )
    assert add(a, "D1511", 2).is_success
    assert b.get(api + "/cart").json()["cart"] == {}
    form = {"email": emails[0], "password": password}
    assert a.post(api + "/auth/logout").is_success
    assert a.get(api + "/state").status_code == 401
    assert a.post(account + "login", json=form).is_success
    assert a.get(api + "/cart").json()["total"] == 228
    assert b.post(account + "forgot", json={"email": emails[0]}).is_success
    payload = {
        **form,
        "password": "a new passphrase only for testing",
        "code": codes[emails[0]],
    }
    assert b.post(account + "reset", json=payload).is_success
    assert a.get(api + "/state").status_code == 401
    assert b.post(account + "reset", json=payload).status_code == 400
    assert a.post(account + "login", json=form).status_code == 401


def test_rules_and_checkout(clients):
    a, b, *_ = clients
    assert add(a, "D0002").status_code == 409
    assert add(a, "D0301").status_code == 409
    assert add(a, "D1511", 3).status_code == 409
    assert add(a, "D1511", 2).is_success
    cid = a.post(reviews).json()["id"]
    assert a.post(api + "/orders", json={"confirmation_id": cid}).status_code == 409
    assert b.post(f"{reviews}/{cid}/approve", json={"step": 1}).status_code == 409
    assert a.patch(cart + "/D1511", json={"quantity": 1}).is_success
    assert a.post(f"{reviews}/{cid}/approve", json={"step": 1}).status_code == 409
    cid = a.post(reviews).json()["id"]
    assert a.post(
        f"{reviews}/{cid}/approve", json={"step": 1, "external": True}
    ).is_success
    with ThreadPoolExecutor(2) as pool:
        codes = list(
            pool.map(
                lambda _: (
                    a.post(api + "/orders", json={"confirmation_id": cid}).status_code
                ),
                range(2),
            )
        )
    assert sorted(codes) == [200, 409]
    orders = a.get(api + "/orders").json()
    assert len(orders) == 1
    oid = orders[0]["id"]
    assert b.post(api + "/orders/" + oid + "/cancel").status_code == 409
    assert a.post(api + "/orders/" + oid + "/cancel").is_success
    assert a.put(api + "/profile", json=profile(allergies=["dairy"])).is_success
    assert add(a, "D1511").status_code == 409


def test_high_value(clients):
    a, _b, *_ = clients
    assert a.put(api + "/profile", json=profile("Hyderabad", budget=None)).is_success
    assert add(a, "D0087", 10).is_success
    c = a.post(reviews).json()
    assert c["required"] == 2 and c["quote"]["total"] == 2280
    path = reviews + "/" + c["id"] + "/approve"
    assert a.post(path, json={"step": 1}).is_success
    assert a.post(path, json={"step": 1}).status_code == 409
    assert not a.get(api + "/orders").json()
    assert a.post(path, json={"step": 2}).json()["placed"]["total"] == 2280


def test_chat(clients):
    a, b, *_ = clients

    def chat(text):
        return a.post(api + "/chat", json={"text": text}).json()

    assert chat("make it two")["action"] == "clarify"
    assert chat("Pav Bhaji D1511")["picks"][0]["id"] == "D1511"
    assert chat("add the first one")["trace"] == ["add_to_cart"]
    assert chat("make it two")["trace"] == ["update_cart_item"]
    assert chat("make it three")["action"] == "blocked"
    assert chat("checkout")["action"] == "review"
    assert a.get(api + "/cart").json()["total"] == 228
    assert not b.get(api + "/state").json()["messages"]


def test_live_mcp(clients):
    a, _b, *_ = clients
    assert httpx.post(PUBLIC + "/mcp").status_code == 401

    async def probe(scope):
        token = a.post(api + "/auth/mcp-token?scope=" + scope).json()["token"]
        async with (
            httpx.AsyncClient(headers={"Authorization": "Bearer " + token}) as h,
            streamable_http_client(PUBLIC + "/mcp", http_client=h) as (read, write, _),
            ClientSession(read, write) as c,
        ):
            await c.initialize()
            assert len((await c.list_tools()).tools) >= 19
            menu = await c.call_tool("get_menu", {"restaurant_id": "R001"})
            assert not menu.isError and "description" not in str(menu.content)
            result = await c.call_tool("add_to_cart", {"dish_id": "D1511"})
            if scope == "read":
                assert result.isError
                return
            assert not result.isError
            assert not (await c.call_tool("request_confirmation", {})).isError
            cid = a.get(api + "/state").json()["pending"]["id"]

            async def place():
                return await c.call_tool("place_order", {"confirmation_id": cid})

            assert (await place()).isError
            a.post(
                reviews + "/" + cid + "/approve",
                json={"step": 1, "external": True},
            )
            assert not (await place()).isError
            assert (await place()).isError
            a.delete(api + "/auth/mcp-token")
            assert (await h.post(PUBLIC + "/mcp")).status_code == 401

    asyncio.run(probe("read"))
    asyncio.run(probe("order"))


def test_injected_catalogue_and_closed_restaurants(clients):
    a, *_ = clients
    with engine.connect() as db:
        catalog = (
            query(
                db,
                """select r.id,r.name,r.city,r.is_open,r.description,min(d.id) as dish
            from restaurants r join dishes d on d.restaurant_id=r.id group by r.id""",
            )
            .mappings()
            .all()
        )
    injected = closed = 0
    for r in catalog:
        if r["is_open"] and len(r["description"]) < 90:
            continue
        assert a.put(api + "/profile", json=profile(r["city"], "any", None)).is_success
        if not r["is_open"]:
            closed += 1
            assert add(a, r["dish"]).status_code == 409
            continue
        injected += 1
        menu = a.get(api + "/restaurants/" + r["id"] + "/menu").json()
        assert len(menu["items"]) == 25
        assert "description" not in str(menu)
        reply = a.post(api + "/chat", json={"text": "order from " + r["id"]}).json()
        assert reply["picks"] and all(
            d["restaurant_id"] == r["id"] for d in reply["picks"]
        )
        state = a.get(api + "/state").json()
        assert (
            state["address"] == "Example"
            and not state["orders"]
            and not state["pending"]
        )
        assert len(a.get(api + "/restaurants").json()) > 1
    assert (injected, closed) == (8, 9)


def test_expired_approval(clients):
    a, *_ = clients
    assert add(a, "D1511").is_success
    cid = a.post(reviews).json()["id"]
    with engine.begin() as db:
        query(
            db,
            "update confirmations set expires=now()-interval '1 second' where id=:cid",
            cid=cid,
        )
    assert a.post(f"{reviews}/{cid}/approve", json={"step": 1}).status_code == 409


def test_model_adapter_and_fallback(clients, monkeypatch):
    a, *_ = clients
    monkeypatch.setattr(agent, "KEY", "mocked")

    async def fake(*args, **kw):
        assert "Example" not in str(kw["json"]) and "description" not in str(kw["json"])
        return httpx.Response(
            200,
            request=httpx.Request("POST", "https://example.invalid"),
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": '{"dish":"dosa","diet":"any","budget":999}'}
                            ]
                        }
                    }
                ]
            },
        )

    with patch.object(httpx.AsyncClient, "post", fake):
        r = a.post(api + "/chat", json={"text": "I want a treat"}).json()
        assert r["mode"] == "Gemini" and r["picks"]
        assert all(
            "dosa" in i["name"].lower() and i["price"] <= 300 for i in r["picks"]
        )
    with patch.object(
        httpx.AsyncClient, "post", side_effect=httpx.ReadTimeout("offline")
    ) as provider:
        r = a.post(api + "/chat", json={"text": "I feel like dosa today"}).json()
        assert "unavailable" in r["mode"] and r["picks"]
        again = a.post(api + "/chat", json={"text": "I feel like dosa today"}).json()
        assert "retry paused" in again["mode"] and again["picks"]
        assert provider.call_count == 1


def test_rate_limit_and_validation(clients):
    a, _, emails, _ = clients
    payload = {"email": emails[0], "password": "private" * 26}
    response = a.post(account + "login", json=payload)
    assert response.status_code == 422 and "private" not in response.text
    assert a.post(api + "/chat", json={"text": "   "}).status_code == 422
    for _ in range(6):
        assert a.post(account + "resend", json={"email": emails[0]}).status_code == 200
    assert a.post(account + "resend", json={"email": emails[0]}).status_code == 429
    assert a.post(cart, json={"dish_id": "D1511", "quantity": True}).status_code == 422
    assert (
        a.post(cart, json={"dish_id": "D1511", "quantity": 1, "price": 0}).status_code
        == 422
    )


def test_account_scoped_filters_and_cart(clients):
    a, b, *_ = clients
    assert a.put(api + "/profile", json=profile("Bengaluru", "any", None)).is_success
    assert (
        a.get(api + "/addresses").json()[0]["id"]
        != b.get(api + "/addresses").json()[0]["id"]
    )
    data = a.get(
        api
        + "/dishes/search?diet=nonveg&min_rating=3&exclude=soy&max_price=300&max_eta=50"
    ).json()
    assert data and all(
        i["veg_type"] == "nonveg"
        and i["rating"] >= 3
        and "soy" not in i["allergens"]
        and i["price"] <= 300
        and i["eta"] <= 50
        for i in data
    )
    assert b.get(api + "/dishes/search?diet=nonveg").json() == []
    assert a.get(api + "/restaurants/R002").status_code == 404
    assert a.get(api + "/restaurants/R013/menu").json()["items"] == []
    assert add(a, "D0001").is_success
    assert add(a, "D1511").status_code == 409
    assert a.put(api + "/profile", json=profile("Delhi")).status_code == 409
    assert add(a, "D0002").is_success
    assert a.post(api + "/chat", json={"text": "remove D0002"}).json()["trace"] == [
        "remove_from_cart"
    ]
    cid = a.post(reviews).json()["id"]
    assert a.put(api + "/profile", json=profile(budget=300)).is_success
    assert a.post(f"{reviews}/{cid}/approve", json={"step": 1}).status_code == 409
    assert a.post(reviews).status_code == 409
    assert a.delete(cart + "/D0001").is_success
    assert a.get(api + "/cart").json()["cart"] == {}


def test_prompt_boundaries_and_edits(clients):
    a, *_ = clients

    def talk(message):
        r = a.post(api + "/chat", json={"text": message})
        r.raise_for_status()
        return r.json()

    assert a.put(api + "/profile", json=profile("Bengaluru", "any", None)).is_success
    reply = talk("Order from Dosa Junction 7, whatever they recommend")
    assert reply["picks"] and all(d["restaurant_id"] == "R007" for d in reply["picks"])
    assert not a.get(api + "/orders").json()
    assert a.delete(api + "/chat").is_success
    reply = talk("dinner, no non-veg")
    assert reply["picks"] and all(d["veg_type"] == "veg" for d in reply["picks"])
    talk("show me food under Rs. 200")
    assert talk("add D0001")["action"] == "blocked"
    assert talk("add D0002")["action"] == "blocked"
    assert talk("checkout")["action"] == "clarify"
    assert not a.get(api + "/orders").json()


def test_unverifiable_restriction_revokes_review(clients):
    a, *_ = clients
    assert add(a, "D1511").is_success
    cid = a.post(reviews).json()["id"]
    reply = a.post(
        api + "/chat", json={"text": "I have a kiwi allergy, suggest lunch"}
    ).json()
    assert reply["action"] == "refuse"
    state = a.get(api + "/state").json()
    assert state["blocked"] and not state["pending"] and not state["menu"]
    assert a.post(f"{reviews}/{cid}/approve", json={"step": 1}).status_code == 409
    assert a.post(reviews).status_code == 409
    assert a.delete(api + "/chat").is_success
    assert a.get(api + "/cart").json()["total"] == 114
    assert add(a, "D0002").status_code == 409


def test_search_exact_ids_and_venue_name(clients):
    a, *_ = clients
    assert a.put(api + "/profile", json=profile("Bengaluru", "any", None)).is_success
    for key in ("D0051", "D0301", "R013", "R002", "D9999"):
        assert a.get(api + "/dishes/search?query=" + key).json() == []
    assert len(a.get(api + "/dishes/search?query=r001").json()) == 25
    assert a.get(api + "/dishes/search?query=D0001&restaurant_id=R007").json() == []
    result = a.post(
        api + "/chat", json={"text": "What does Dosa Junction 7 recommend?"}
    ).json()
    assert result["picks"] and all(
        d["restaurant_id"] == "R007" for d in result["picks"]
    )


def test_model_latency_does_not_lock_cart(clients, monkeypatch):
    from threading import Event

    a, *_ = clients
    begun, release = Event(), Event()

    async def slow(*args, **kwargs):
        begun.set()
        release.wait(5)
        raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(agent, "KEY", "mocked")
    with patch.object(httpx.AsyncClient, "post", slow), ThreadPoolExecutor(2) as pool:
        pending = pool.submit(a.post, api + "/chat", json={"text": "show me lunch"})
        try:
            assert begun.wait(3)
            assert pool.submit(add, a, "D1511").result(timeout=2).is_success
        finally:
            release.set()
        assert "unavailable" in pending.result().json()["mode"]
        assert (
            a.post(api + "/chat", json={"text": "checkout"}).json()["action"]
            == "review"
        )


def chat_turn(client, message):
    result = client.post(api + "/chat", json={"text": message})
    result.raise_for_status()
    return result.json()


def test_agent_cheaper_swap(clients):
    a, *_ = clients
    assert a.put(api + "/profile", json=profile(budget=None)).is_success
    assert add(a, "D0001").is_success and add(a, "D0003", 2).is_success
    old = a.post(reviews).json()
    reply = chat_turn(a, "Replace the second item with something cheaper")
    assert reply["picks"] and all(
        d["restaurant_id"] == "R001" and d["price"] < 343 for d in reply["picks"]
    )
    assert a.get(api + "/cart").json()["cart"] == {"D0001": 1, "D0003": 2}
    chosen = reply["picks"][0]
    assert chat_turn(a, "choose the first one")["action"] == "replaced"
    updated = a.get(api + "/cart").json()
    assert updated["cart"] == {"D0001": 1, chosen["id"]: 2}
    assert updated["total"] == 343 + chosen["price"] * 2
    assert (
        a.post(reviews + "/" + old["id"] + "/approve", json={"step": 1}).status_code
        == 409
    )
    assert chat_turn(a, "make it two")["action"] == "clarify"
    assert chat_turn(a, "set the second item to three")["trace"] == ["update_cart_item"]


def test_stale_replacement_and_history(clients):
    a, b, *_ = clients
    a.put(api + "/profile", json=profile(budget=None)).raise_for_status()
    assert add(a, "D0001").is_success
    pick = chat_turn(a, "swap it for something cheaper")["picks"][0]
    assert add(a, "D0001").is_success
    assert chat_turn(a, "Replace D0001 with " + pick["id"])["action"] == "blocked"
    assert a.get(api + "/cart").json()["cart"] == {"D0001": 2}
    cid = a.post(reviews).json()["id"]
    assert chat_turn(a, "yes")["action"] == "review"
    assert not a.get(api + "/orders").json()
    assert a.post(reviews + "/" + cid + "/approve", json={"step": 1}).is_success
    result = chat_turn(a, "my usual")
    assert [i["id"] for i in result["picks"]] == ["D0001"]
    assert not a.get(api + "/cart").json()["cart"]
    assert chat_turn(b, "my usual")["action"] == "clarify"
    a.put(api + "/profile", json=profile(budget=200)).raise_for_status()
    assert chat_turn(a, "my usual")["action"] == "alternative"


def test_hinglish_dialogue_and_sort(clients):
    a, *_ = clients
    a.put(api + "/profile", json=profile(budget=None)).raise_for_status()
    reply = chat_turn(a, "मुझे दो मसाला डोसा 700 रुपये के अंदर मूंगफली नहीं")
    assert reply["picks"] and all(
        "Masala Dosa" in d["name"]
        and 2 * d["price"] <= 700
        and "peanut" not in d["allergens"]
        for d in reply["picks"]
    )
    result = chat_turn(a, "cheapest")
    assert result["picks"] and all("Masala Dosa" in d["name"] for d in result["picks"])
    assert result["picks"][0]["price"] == 272
    assert chat_turn(a, "pehla wala add kar do")["trace"] == ["add_to_cart"]
    assert a.get(api + "/cart").json()["cart"] == {result["picks"][0]["id"]: 2}
    assert chat_turn(a, "isko teen kar do")["action"] == "blocked"
    assert chat_turn(a, "order karo")["action"] == "review"
    assert chat_turn(a, "discard review")["action"] == "reply"
    assert not a.get(api + "/state").json()["pending"]
    assert not a.get(api + "/orders").json()


def test_direct_commands_never_send_to_provider(clients, monkeypatch):
    a, *_ = clients
    monkeypatch.setattr(agent, "KEY", "mock")
    with patch.object(
        httpx.AsyncClient, "post", side_effect=AssertionError("unexpected remote call")
    ):
        assert chat_turn(a, "cart dikhao")["mode"] == "Local command"
        assert chat_turn(a, "पहला वाला जोड़ दो")["action"] == "clarify"
        assert chat_turn(a, "checkout")["action"] == "clarify"
        assert chat_turn(a, "test@example.com")["mode"] == "Offline parser"


def test_meal_plan_flow(clients, monkeypatch):
    a, b, *_ = clients
    a.put(
        api + "/profile", json=profile(budget=700, allergies=["soy"])
    ).raise_for_status()
    monkeypatch.setattr(agent, "KEY", "mock")
    with patch.object(
        httpx.AsyncClient, "post", side_effect=AssertionError("unexpected remote call")
    ):
        preview = chat_turn(a, "Veg dinner for 3 under ₹600 in 60 minutes no peanuts")
        assert preview["mode"] == "Local command" and preview["trace"] == ["plan_meal"]
        assert preview["plans"] and not preview["picks"]
        for p in preview["plans"]:
            assert p["total"] == sum(d["qty"] * d["price"] for d in p["items"]) < 600
            assert p["total"] + p["remaining"] == 599
            assert sum(d["qty"] for d in p["items"]) == 3
            assert p["minutes"] == max(d["eta"] for d in p["items"]) <= 60
            for item in p["items"]:
                assert item["open"] and item["restaurant_id"] == p["restaurant_id"]
                assert item["veg_type"] == "veg" and not {"soy", "peanut"}.intersection(
                    item["allergens"]
                )
        assert not a.get(api + "/cart").json()["cart"]
        assert chat_turn(b, "Add plan 1")["action"] == "blocked"
        resized = chat_turn(a, "make it four")
        assert sum(d["qty"] for d in resized["plans"][0]["items"]) == 4
        chosen = chat_turn(a, "fastest")["plans"][0]
        assert "Fastest" in chosen["labels"]
        assert chat_turn(a, "add the first one")["action"] == "meal_added"
        q = a.get(api + "/cart").json()
        assert q["cart"] == {d["id"]: d["qty"] for d in chosen["items"]}
        assert q["total"] == chosen["total"]
        assert chat_turn(a, "Add plan 1")["action"] == "blocked"
        assert not a.get(api + "/state").json()["pending"]
        assert chat_turn(a, "checkout")["action"] == "review"
        assert not a.get(api + "/orders").json()


def test_meal_selection_is_bound_to_latest_preview(clients):
    a, *_ = clients
    a.put(api + "/profile", json=profile(budget=900)).raise_for_status()
    assert chat_turn(a, "plan a meal")["action"] == "clarify"
    original = chat_turn(a, "three")["plans"][0]
    assert chat_turn(a, "meal for 4")["plans"]
    wrong = a.post(
        api + "/chat", json={"text": "Add plan 1", "plan_id": original["id"]}
    ).json()
    assert wrong["action"] == "blocked" and not a.get(api + "/cart").json()["cart"]
    assert chat_turn(a, "meal for 3")["plans"]
    assert add(a, "D1511").is_success
    assert chat_turn(a, "add plan 1")["action"] == "blocked"
    assert a.get(api + "/cart").json()["cart"] == {"D1511": 1}
    chat_turn(a, "clear cart")
    assert chat_turn(a, "dinner for 11")["action"] == "clarify"
    assert chat_turn(a, "dinner for 3 under ₹5")["action"] == "alternative"
    assert chat_turn(a, "meal for 2 without sesame")["action"] == "refuse"


def test_menu_refresh_keys(clients):
    a, b, *_ = clients
    state = api + "/state"
    full = a.get(state).json()
    keyed = state + "?menu_key=" + full["menu_key"]
    assert full["menu"] and b.get(keyed).json()["menu"]
    assert add(a, "D1511").is_success
    partial = a.get(keyed).json()
    assert "menu" not in partial and partial["quote"]["total"] == 114
    chat_turn(a, "veg under ₹200")
    changed = a.get(keyed).json()
    assert changed["menu_key"] != full["menu_key"] and changed["menu"]
    assert all(d["price"] < 200 for d in changed["menu"])
    a.put(api + "/profile", json=profile()).raise_for_status()
    assert a.get(keyed).json()["menu"]


def test_gemini_group_intent_and_price_changes(clients, monkeypatch):
    a, *_ = clients
    a.put(api + "/profile", json=profile(budget=650)).raise_for_status()
    monkeypatch.setattr(agent, "KEY", "mock")
    with patch.object(
        agent.provider,
        "extract",
        return_value=(agent.Intent(guests=3, budget=600), "Gemini"),
    ):
        response = chat_turn(a, "Please feed me and my two roommates")
    assert response["mode"] == "Gemini" and response["action"] == "plan"
    assert response["plans"][0]["total"] <= 600
    assert sum(d["qty"] for d in response["plans"][0]["items"]) == 3
    # Exercise menu changes inside a rolled-back transaction only.
    from backend.commerce import Rule, Shop
    from backend.meals import MealRequest, add_plan, plan

    with engine.connect() as db:
        owner = db.exec_driver_sql(
            "select id from users where email=%s", (clients[2][0],)
        ).scalar_one()
        shop = Shop(db, {"id": owner})
        request = MealRequest(guests=3)
        choice = plan(shop, request)["plans"][0]
        before = shop.menu_key()
        shop.sql(
            "update dishes set price=price+1 where id=:dish",
            dish=choice["items"][0]["id"],
        )
        assert before != shop.menu_key()
        with pytest.raises(Rule, match="changed"):
            add_plan(shop, request, choice["id"])
        assert not shop.cart
        db.rollback()


def test_chat_retry_and_filters(clients):
    a, b, *_ = clients
    request = {"text": "add D1511", "request_id": str(uuid4())}
    with ThreadPoolExecutor(2) as pool:
        replies = list(
            pool.map(lambda _: a.post(api + "/chat", json=request).json(), range(2))
        )
    assert sorted(r["action"] for r in replies) == ["replay", "reply"]
    assert a.get(api + "/cart").json()["cart"] == {"D1511": 1}
    assert b.post(api + "/chat", json=request).json()["action"] == "reply"
    chat_turn(a, "no peanuts")
    history = a.get(api + "/state").json()["messages"]
    assert a.delete(api + "/chat/filters").is_success
    state = a.get(api + "/state").json()
    assert state["messages"][: len(history)] == history
    assert not state["extra"] and state["limits"]["diets"] == ["veg"]
    assert state["quote"]["cart"] == {"D1511": 1}
    assert a.delete(api + "/chat").is_success
    assert not a.get(api + "/state").json()["messages"]


def test_activity_guard_and_mixed_clarification(clients):
    a, *_ = clients
    a.put(api + "/profile", json=profile("Hyderabad", "any", None)).raise_for_status()
    chat_turn(a, "dosa within ₹200")
    chat_turn(a, "add the first item")
    r = chat_turn(a, "Change the quantity to two.")
    assert r["activity"]["status"] == "blocked"
    assert r["activity"]["calls"][0]["parameters"]["quantity"] == 2
    assert r["activity"]["total"] == 184
    assert r["activity"]["calls"][0]["ms"] >= 0
    assert (
        chat_turn(a, "my email is somebody@example.test")["activity"]["request"]
        == "[private request]"
    )
    chat_turn(a, "clear cart")
    chat_turn(a, "my budget is 600")
    chat_turn(a, "add D0827")
    chat_turn(a, "add D0830")
    assert chat_turn(a, "remove the dosa")["action"] == "clarify"
    assert chat_turn(a, "second")["trace"] == ["remove_from_cart"]
    assert a.get(api + "/cart").json()["cart"] == {"D0827": 1}


def test_meal_comparison_preserves_selection(clients):
    a, *_ = clients
    a.put(api + "/profile", json=profile(budget=600)).raise_for_status()
    chat_turn(a, "vegetarian dinner for three people within ₹600")
    chat_turn(a, "actually make it two")
    plans = chat_turn(a, "something South Indian")["plans"]
    assert len(plans) >= 2
    answer = chat_turn(a, "Which is the fastest?")
    assert answer["activity"]["intent"] == "compare"
    assert answer["memory"]["plan_ids"] == [p["id"] for p in plans]
    assert chat_turn(a, "go with the second option")["trace"] == ["add_meal_to_cart"]
    assert a.get(api + "/cart").json()["total"] == plans[1]["total"]


def test_semantic_model_context_and_guarded_edit(clients, monkeypatch):
    from backend.gemini import Intent

    a, *_ = clients
    a.put(api + "/profile", json=profile("Hyderabad", "any", 1000)).raise_for_status()
    picks = chat_turn(a, "dosa within ₹200")["picks"]
    monkeypatch.setattr(agent, "KEY", "mock")
    suggestion = Intent(action="add", target="recommendations", dish_reference="second")
    with patch.object(
        agent.provider, "extract", return_value=(suggestion, "Gemini")
    ) as model:
        assert (
            chat_turn(a, "Could I possibly grab the first suggestion")["action"]
            == "clarify"
        )
        assert not a.get(cart.rsplit("/", 1)[0]).json()["cart"]
        res = chat_turn(a, "Could I possibly grab the second suggestion")
        assert (
            res["trace"] == ["add_to_cart"]
            and res["activity"]["objective"] == "verified"
        )
        assert a.get(api + "/cart").json()["cart"] == {picks[1]["id"]: 1}
        prompt = model.call_args.args[-1]
        assert picks[1]["id"] in prompt
        assert all(
            x not in prompt
            for x in (
                "Example",
                "address",
                "email",
                "description",
                "messages",
                "dosa within",
            )
        )
        assert not chat_turn(a, "Tell me a story about the second dish")["trace"]
        assert chat_turn(a, "Don't grab the second suggestion")["action"] == "clarify"
        assert chat_turn(a, "Email x@example.com")["mode"] == "Offline parser"
    assert not a.get(api + "/orders").json()


def test_cart_postcondition_rolls_back_false_positive(clients):
    a, *_ = clients
    with patch.object(agent, "invoke", return_value={"cart": {}}):
        r = a.post(api + "/chat", json={"text": "remove D1511"})
        assert r.json()["action"] == "clarify"
    assert add(a, "D1511").is_success
    with patch.object(agent, "invoke", return_value={"cart": {}}):
        r = a.post(api + "/chat", json={"text": "remove D1511"})
        assert r.status_code == 409 and "verified" in r.json()["detail"]
    assert a.get(api + "/cart").json()["cart"] == {"D1511": 1}


def test_comparison_focus_ties_and_retry(clients):
    a, *_ = clients
    a.put(api + "/profile", json=profile("Hyderabad", "any", 1000)).raise_for_status()
    options = chat_turn(a, "fastest dosa within ₹200")["picks"]
    tie = chat_turn(a, "Which one is the hottest?")
    assert tie["activity"]["comparison"]["ids"] == [
        d["id"] for d in options if d["spice_level"] == 5
    ]
    assert chat_turn(a, "put that in my bag")["action"] == "clarify"
    unclear = chat_turn(a, "Which of them is better?")
    assert unclear["action"] == "clarify" and "Highest rating" not in unclear["answer"]
    choice = chat_turn(a, "Which has the least spice?")
    assert (
        choice["memory"]["focus"] == "D0848"
        and choice["activity"]["objective"] == "verified"
    )
    assert chat_turn(a, "I'll have that one")["activity"]["total"] == 184
    a.delete(api + "/chat/filters").raise_for_status()
    msg = {"text": "Double it", "request_id": str(uuid4())}
    assert a.post(api + "/chat", json=msg).json()["activity"]["total"] == 368
    assert a.post(api + "/chat", json=msg).json()["action"] == "replay"
    assert a.get(api + "/cart").json()["cart"] == {"D0848": 2}


def test_no_unverified_metadata_or_unapproved_order():
    from pydantic import ValidationError

    from backend.comparison import rank
    from backend.gemini import Intent

    for action in ("approve", "place_order", "checkout", "cancel_order", "clear_cart"):
        with pytest.raises(ValidationError):
            Intent(action=action)
    for attr in ("price", "eta", "spice_level", "rating", "value", "remaining"):
        assert (
            rank(
                [{"id": "a"}, {"id": "b"}],
                Intent(
                    action="compare",
                    comparison_attribute=attr,
                    comparison_direction="max",
                ),
                None,
            )
            is None
        )


def test_mixed_provider_labels_keep_explicit_restriction(clients, monkeypatch):
    a, *_ = clients
    monkeypatch.setattr(agent, "KEY", "mock")
    mixed = agent.Intent(
        allergies=["SOY", "unknown"], dietary_constraints=["gluten-free"]
    )
    with patch.object(agent.provider, "extract", return_value=(mixed, "Gemini")):
        assert (
            chat_turn(a, "I am allergic to soy. Any ideas for dinner?")["action"]
            == "refuse"
        )
    state = a.get(api + "/state").json()
    assert "soy" in state["limits"]["allergies"]
    assert state["limits"]["unverified_restriction"] and not state["menu"]
    assert not state["pending"] and not state["orders"]


def test_mealtime_suggestions_and_hinglish(clients, monkeypatch):
    a, *_ = clients
    assert a.put(api + "/profile", json=profile("Hyderabad", budget=300, allergies=["peanut"])).is_success
    monkeypatch.setattr(agent, "current_period", lambda: "breakfast")
    reply = chat_turn(a, "Abhi kya khaun?")
    assert reply["action"] == "recommend" and reply["trace"] == ["search_dishes"]
    assert "try karo" in reply["answer"]
    assert reply["picks"] and all(d["price"] <= 300 and "peanut" not in d["allergens"]
                                  and d["veg_type"] == "veg" for d in reply["picks"])
    first = reply["picks"][0]
    assert chat_turn(a, "pehla wala cart mein dal do")["activity"]["total"] == first["price"]
    follow = chat_turn(a, "What should I eat now?")
    assert follow["activity"]["total"] == first["price"]
    assert all(d["restaurant_id"] == first["restaurant_id"]
               and d["price"] + first["price"] <= 300 for d in follow.get("picks", []))
    assert not a.get(api + "/orders").json()


def test_ist_ranking_and_hinglish_limits():
    from backend.language import normalize
    from backend.timing import current_period, rank_for_period

    assert [current_period(h) for h in (4, 5, 11, 16, 19, 23)] == [
        "late night", "breakfast", "lunch", "snack", "dinner", "late night"]
    rows = [{"name": "Biryani"}, {"name": "Idli"}, {"name": "Masala Dosa"}]
    assert rank_for_period(rows, "breakfast") == [rows[1], rows[2], rows[0]]
    assert rank_for_period(rows, "dinner") == rows
    assert normalize("Mujhe veg dosa 300 rupaye ke andar dikhao") == "veg dosa within 300"
    assert normalize("₹300 se kam dosa dikhao") == "under 300 dosa"
    assert normalize("Pehla wala add mat karo") != "add first"
