"""The same registered tools serve HTTP clients and LangGraph."""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .auth import identity
from .commerce import Diet, Rule, Shop
from .db import PUBLIC, engine
from .meals import MealRequest, add_plan, plan

url = urlsplit(PUBLIC)
mcp = FastMCP(
    "Twiggy Genie",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[url.netloc],
        allowed_origins=[PUBLIC],
    ),
)
current = ContextVar("internal_shop", default=None)


@contextmanager
def use(scope="read"):
    local = current.get()
    if local:
        yield local
        return
    request = mcp.get_context().request_context.request
    raw = request.headers.get("authorization", "").removeprefix("Bearer ")
    with engine.begin() as db:
        user = identity(db, raw, "mcp", scope)
        shop = Shop(db, user)
        if not shop.p["address_id"]:
            raise Rule("Complete your delivery profile on the website.")
        yield shop


async def invoke(shop, name, **kwargs):
    token = current.set(shop)
    try:
        result = await mcp.call_tool(name, kwargs)
        return result[1] if isinstance(result, tuple) else json.loads(result[0].text)
    finally:
        current.reset(token)


@mcp.tool()
def get_user_profile() -> dict:
    """Read your delivery city, dietary preferences and active limits."""
    with use() as s:
        return {"city": s.p["city"], "diet": s.p["diet"], **s.limits()}


@mcp.tool()
def list_addresses() -> dict:
    """Read the current delivery address for the authenticated account."""
    with use() as s:
        return {
            "addresses": [{k: str(s.p[k]) for k in ("address_id", "address", "city")}]
        }


@mcp.tool()
def search_restaurants(
    query: str = "", cuisine: str = "", open_only: bool = True, min_rating: float = 0
) -> dict:
    """Search the delivery city by restaurant name, ID, cuisine or minimum rating."""
    with use() as s:
        return {"items": s.restaurants(query, cuisine, open_only, min_rating)}


@mcp.tool()
def get_menu(restaurant_id: str) -> dict:
    """Get a single local restaurant's eligible dishes by original ID, e.g. R001."""
    with use() as s:
        return {"items": s.search(restaurant_id=restaurant_id)}


@mcp.tool()
def search_dishes(
    query: str = "",
    cuisine: str = "",
    restaurant_id: str = "",
    spicy: bool = False,
    diet: Diet = "any",
    exclude: list[str] | None = None,
    max_price: int | None = None,
    max_eta: int | None = None,
    min_rating: float = 0,
    min_spice: int = 0,
    quantity: int = 1,
    sort_by: Literal["recommended", "price", "eta"] = "recommended",
) -> dict:
    """Find up to 25 eligible dishes. Optional filters only narrow account constraints."""
    with use() as s:
        items = s.search(
            query,
            cuisine,
            restaurant_id,
            spicy,
            diet,
            exclude,
            max_price,
            max_eta,
            min_rating,
            min_spice,
            quantity,
            sort_by,
        )
        return {"items": items[:25], "count": len(items)}


@mcp.tool()
def plan_meal(request: MealRequest) -> dict:
    """Compare meals for 2–10 people. Budget is the whole meal. Preview only."""
    with use() as s:
        return plan(s, request)


@mcp.tool()
def add_meal_to_cart(request: MealRequest, plan_id: str) -> dict:
    """Use the request and selected plan ID returned by plan_meal. Requires an empty cart. Does not order."""
    with use("cart") as s:
        return add_plan(s, request, plan_id)


@mcp.tool()
def estimate_eta(dish_id: str) -> dict:
    """Estimate preparation and travel minutes for a selected dish."""
    with use() as s:
        q = s.quote({dish_id: 1})
        return {
            "eta_minutes": q["minutes"],
            "prep_minutes": q["items"][0]["prep_minutes"],
        }


@mcp.tool()
def get_cart() -> dict:
    """Return the current validated cart, delivery estimate and total in INR."""
    with use() as s:
        return s.quote()


@mcp.tool()
def add_to_cart(dish_id: str, quantity: int = 1) -> dict:
    """Add 1–99 units to your cart. This does not submit an order."""
    with use("cart") as s:
        return s.change(dish_id, quantity, True)


@mcp.tool()
def update_cart_item(
    dish_id: str,
    quantity: int,
    replacement_id: str | None = None,
    version: int | None = None,
) -> dict:
    """Set quantity or remove with zero. For a cheaper same-restaurant swap, send the original quantity, replacement_id and current cart version. Edits revoke reviews."""
    with use("cart") as s:
        if replacement_id is not None:
            return s.replace_cheaper(dish_id, replacement_id, quantity, version)
        return s.change(dish_id, quantity)


@mcp.tool()
def remove_from_cart(dish_id: str) -> dict:
    """Remove an existing cart item."""
    with use("cart") as s:
        return s.change(dish_id, 0)


@mcp.tool()
def clear_cart() -> dict:
    """Empty the cart and discard pending approvals."""
    with use("cart") as s:
        return s.clear()


@mcp.tool()
def get_cart_quote() -> dict:
    """Calculate the exact payable amount and ETA for your current cart."""
    return get_cart()


@mcp.tool()
def request_confirmation() -> dict:
    """Create a five-minute review. The owner must approve for external checkout on the site."""
    with use("cart") as s:
        return {**s.review(), "review_url": PUBLIC + "/?review=1"}


@mcp.tool()
def place_order(confirmation_id: UUID) -> dict:
    """Submit a simulated order only after independent browser approval. Single use."""
    with use("order") as s:
        return s.place(confirmation_id)


@mcp.tool()
def list_orders() -> dict:
    """Show your order history, newest first."""
    with use() as s:
        return {"orders": s.orders()}


@mcp.tool()
def get_order_status(order_id: UUID) -> dict:
    """Read your order and its current lifecycle status."""
    with use() as s:
        return s.orders(order_id)[0]


@mcp.tool()
def cancel_order(order_id: UUID) -> dict:
    """Cancel your own order before preparation starts."""
    with use("order") as s:
        return s.cancel(order_id)
