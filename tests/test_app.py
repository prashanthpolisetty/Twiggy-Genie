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
    monkeypatch.setattr(agent, "_retry_after", 0.0)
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
            assert len((await c.list_tools()).tools) >= 17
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
        r = a.post(api + "/chat", json={"text": "dosa"}).json()
        assert "unavailable" in r["mode"] and r["picks"]
        again = a.post(api + "/chat", json={"text": "dosa"}).json()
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
