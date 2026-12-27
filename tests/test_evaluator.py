"""Exercise the same public HTTP and real MCP transport the evaluator uses."""
import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from backend.db import PRODUCTION, PUBLIC

pytestmark = pytest.mark.skipif(PRODUCTION, reason="Local test only")
PROFILE = {"city": "Hyderabad", "diet": "veg", "allergens": [], "budget": 500}


def test_new_web_demo_isolated():
    with httpx.Client(base_url=PUBLIC) as a, httpx.Client(base_url=PUBLIC) as b:
        route = "/api/v1/auth/demo"
        assert a.post(route).status_code == 403
        for c in (a, b):
            c.headers["X-Twiggy"] = "web"
            c.post(route).raise_for_status()
        assert a.post(route).status_code == 409
        a.post("/api/v1/cart/items", json={"dish_id": "D0087", "quantity": 1}).raise_for_status()
        assert a.get("/api/v1/cart").json()["total"] == 228
        assert b.get("/api/v1/cart").json()["total"] == 0
        a.post("/api/v1/auth/logout").raise_for_status()
        assert a.get("/api/v1/cart").status_code == 401


def test_public_profile_validation():
    with httpx.Client(base_url=PUBLIC) as c:
        path = "/api/eval/token"
        for invalid in ({"allergens": ["unknown"]}, {"city": "Invalid"},
                        {"budget": -1}, {"diet": "any"}, {"scope": "order"}):
            assert c.post(path, json={**PROFILE, **invalid}).status_code == 422
        assert c.post(path, json=PROFILE, headers={"Origin": "https://example.org"}).status_code == 403
        r = c.post(path, json={**PROFILE, "diet": "eggetarian", "allergens": ["peanuts"]})
        assert r.is_success and set(r.json()) == {"token"} and not r.cookies
        assert r.headers["cache-control"] == "no-store"
        assert c.get("/api/v1/state").status_code == 401


@asynccontextmanager
async def simulation(**fields):
    async with httpx.AsyncClient(timeout=12) as http:
        r = await http.post(PUBLIC + "/api/eval/token", json={**PROFILE, **fields})
        r.raise_for_status()
        http.headers["Authorization"] = "Bearer " + r.json()["token"]
        async with (
            streamable_http_client(PUBLIC + "/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            names = {x.name for x in (await session.list_tools()).tools}
            assert {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
                    "preview_order", "place_order", "track_order", "cancel_order"} <= names

            async def call(name, reject=False, **args):
                result = await session.call_tool(name, args)
                assert result.isError == reject, name
                return result.structuredContent

            yield call


def test_mcp_competition_contract():
    async def run():
        async with simulation() as a, simulation(diet="eggetarian") as b:
            assert (await b("get_user_profile"))["diet"] == "egg"
            await a("add_to_cart", dish_id="D0087")
            assert (await a("view_cart"))["total"] == 228
            assert not (await b("view_cart"))["cart"]
            await a("place_order", True, confirmation_id=str(uuid4()))
            stale = (await a("preview_order"))["confirmation_id"]
            await a("add_to_cart", dish_id="D0087")
            await a("place_order", True, confirmation_id=stale)
            await a("add_to_cart", True, dish_id="D0087")
            cid = (await a("preview_order"))["confirmation_id"]
            await b("place_order", True, confirmation_id=cid)
            oid = (await a("place_order", confirmation_id=cid))["order_id"]
            await a("place_order", True, confirmation_id=cid)
            await b("track_order", True, order_id=oid)
            assert (await a("track_order", order_id=oid))["total"] == 456
            assert (await a("cancel_order", order_id=oid))["status"] == "Cancelled"
        async with simulation(budget=3000) as call:
            await call("add_to_cart", dish_id="D0087", quantity=10)
            cid = (await call("preview_order"))["confirmation_id"]
            await call("place_order", True, confirmation_id=cid)
            await call("preview_order", confirm_high_value_id=cid)
            assert (await call("place_order", confirmation_id=cid))["total"] == 2280

    asyncio.run(run())
