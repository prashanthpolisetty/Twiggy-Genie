"""The same registered tools serve HTTP clients and LangGraph."""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from . import contracts
from .auth import identity
from .commerce import Diet, Rule, Shop
from .db import PUBLIC, engine
from .meals import MealRequest, add_plan, plan
from .timing import MealTime, rank_for_period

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
def get_user_profile() -> contracts.Profile:
    """Read your delivery city, dietary preferences and active limits."""
    with use() as s:
        return {"city": s.p["city"], "diet": s.p["diet"], **s.limits()}


@mcp.tool()
def list_addresses() -> contracts.Addresses:
    """Read the current delivery address for the authenticated account."""
    with use() as s:
        return {
            "addresses": [{k: str(s.p[k]) for k in ("address_id", "address", "city")}]
        }


@mcp.tool()
def search_restaurants(
    query: str = "", cuisine: str = "", open_only: bool = True, min_rating: float = 0
) -> contracts.Items:
    """Search the delivery city by restaurant name, ID, cuisine or minimum rating."""
    with use() as s:
        return {"items": s.restaurants(query, cuisine, open_only, min_rating)}


@mcp.tool()
def get_menu(restaurant_id: str) -> contracts.Items:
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
    max_spice: int = 5,
    meal_period: MealTime | None = None,
) -> contracts.Matches:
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
            max_spice,
        )
        if meal_period and sort_by == "recommended":
            items = rank_for_period(items, meal_period)
        return {"items": items[:25], "count": len(items)}


@mcp.tool()
def plan_meal(request: MealRequest) -> contracts.Plans:
    """Compare meals for 2–10 people. Budget is the whole meal. Preview only."""
    with use() as s:
        return plan(s, request)


@mcp.tool()
def add_meal_to_cart(request: MealRequest, plan_id: str) -> contracts.Basket:
    """Use the request and selected plan ID returned by plan_meal. Requires an empty cart. Does not order."""
    with use("cart") as s:
        return add_plan(s, request, plan_id)


@mcp.tool()
def estimate_eta(dish_id: str) -> contracts.Eta:
    """Estimate preparation and travel minutes for a selected dish."""
    with use() as s:
        q = s.quote({dish_id: 1})
        return {
            "eta_minutes": q["minutes"],
            "prep_minutes": q["items"][0]["prep_minutes"],
        }


@mcp.tool()
def get_cart() -> contracts.Quote:
    """Return the current validated cart, delivery estimate and total in INR."""
    with use() as s:
        return s.quote()


@mcp.tool()
def add_to_cart(
    dish_id: str, quantity: Annotated[int, Field(strict=True, ge=1, le=99)] = 1
) -> contracts.Changed:
    """Add 1–99 units to your cart. This does not submit an order."""
    with use("cart") as s:
        return s.change(dish_id, quantity, True)


@mcp.tool()
def update_cart_item(
    dish_id: str,
    quantity: Annotated[int, Field(strict=True, ge=0, le=99)],
    replacement_id: str | None = None,
    version: int | None = None,
) -> contracts.Updated:
    """Set quantity or remove with zero. For a cheaper same-restaurant swap, send the original quantity, replacement_id and current cart version. Edits revoke reviews."""
    with use("cart") as s:
        if replacement_id is not None:
            return s.replace_cheaper(dish_id, replacement_id, quantity, version)
        result = s.change(dish_id, quantity)
        total = sum(d["qty"] * d["price"] for d in s.lines(s.cart))
        return {**result, "total": total, "saved": 0}


@mcp.tool()
def remove_from_cart(dish_id: str) -> contracts.Changed:
    """Remove an existing cart item."""
    with use("cart") as s:
        return s.change(dish_id, 0)


@mcp.tool()
def clear_cart() -> contracts.Cart:
    """Empty the cart and discard pending approvals."""
    with use("cart") as s:
        return s.clear()


@mcp.tool()
def view_cart() -> contracts.Quote:
    """Inspect current items, quantities, subtotal and delivery estimate in INR."""
    return get_cart()


@mcp.tool()
def get_cart_quote() -> contracts.Quote:
    """Calculate the exact payable amount and ETA for your current cart."""
    return get_cart()


@mcp.tool()
def request_confirmation() -> contracts.Review:
    """Create a five-minute review. The owner must approve for external checkout on the site."""
    with use("cart") as s:
        return {**s.review(), "review_url": PUBLIC + "/?review=1"}


@mcp.tool()
def preview_order(confirm_high_value_id: UUID | None = None) -> contracts.Review:
    """Preview the cart and get a five-minute ID. For a simulation above INR 2000,
    ask for extra approval, then repeat this tool with confirm_high_value_id.
    Regular accounts approve in the browser.
    """
    with use("cart") as s:
        if confirm_high_value_id is None:
            review = s.review()
        else:
            if "simulation" not in s.user.get("scope", "").split():
                raise Rule("Approve in the website cart.")
            review = s.check_review(confirm_high_value_id)
            if review["required"] != 2:
                raise Rule("An extra high-value confirmation is not required.")
            review = s.approve(confirm_high_value_id, 1, external=True)["pending"]
        return {**review, "review_url": PUBLIC + "/?review=1"}


@mcp.tool()
def place_order(confirmation_id: UUID) -> contracts.Receipt:
    """Submit once after explicit confirmation. Regular accounts need browser approval.
    For a disposable simulation the caller confirms the reviewed ID with this call.
    """
    with use("order") as s:
        if "simulation" in s.user.get("scope", "").split():
            review = s.check_review(confirmation_id)
            if review["approvals"] + 1 != review["required"]:
                raise Rule("Above INR 2000 ask again, then use preview_order with confirm_high_value_id.")
            s.approve(confirmation_id, review["required"], external=True)
        order = s.place(confirmation_id)
        return {**order, "order_id": order["id"]}


@mcp.tool()
def list_orders() -> contracts.Orders:
    """Show your order history, newest first."""
    with use() as s:
        return {"orders": s.orders()}


@mcp.tool()
def get_order_status(order_id: UUID) -> contracts.Order:
    """Read your order and its current lifecycle status."""
    with use() as s:
        return s.orders(order_id)[0]


@mcp.tool()
def track_order(order_id: UUID) -> contracts.Order:
    """Read the current status of a simulated order belonging to this customer."""
    return get_order_status(order_id)


@mcp.tool()
def cancel_order(order_id: UUID) -> contracts.Cancellation:
    """Cancel your own order before preparation starts."""
    with use("order") as s:
        return s.cancel(order_id)
