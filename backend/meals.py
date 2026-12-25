"""Compare one-restaurant meals with one portion per guest, using live menu data."""

import hashlib
import json
from collections import defaultdict
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .commerce import Diet, Rule


class MealRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    guests: int = Field(ge=2, le=10)
    budget: int | None = Field(None, ge=0, le=1000000)
    minutes: int | None = Field(None, ge=0)
    diet: Diet = "any"
    exclude: list[str] = Field(default_factory=list, max_length=7)
    cuisine: str = ""
    restaurant_id: str = ""
    query: str = ""
    spicy: bool = False
    sort_by: Literal["recommended", "price", "eta"] = "recommended"


def plan(shop, request):
    limits = shop.limits()
    budget = min(
        (b for b in (limits["budget"], request.budget) if b is not None), default=None
    )
    groups = defaultdict(list)
    for d in shop.search(
        query=request.query,
        cuisine=request.cuisine,
        restaurant_id=request.restaurant_id,
        spicy=request.spicy,
        diet=request.diet,
        exclude=request.exclude,
        max_eta=request.minutes,
        max_price=budget,
    ):
        if d["cuisine"] == "Desserts" and not (
            request.query or request.cuisine or request.restaurant_id
        ):
            continue
        if request.query and not all(
            w in (d["name"] + " " + d["id"]).lower()
            for w in request.query.lower().split()
        ):
            continue
        groups[d["restaurant_id"]].append(d)

    # Best per objective, without materializing every combination. For an odd
    # group, give the extra portion to the cheaper dish to minimize the bill.
    winners = {}
    n = request.guests

    def consider(a, b=None):
        if b is None:
            total, eta, rating = n * a["price"], a["eta"], a["rating"]
        else:
            total = ((n + 1) // 2) * a["price"] + (n // 2) * b["price"]
            eta = max(a["eta"], b["eta"])
            rating = (a["rating"] + b["rating"]) / 2
        if budget is not None and total > budget:
            return
        scores = {
            "recommended": (b is None, -rating, eta, total),
            "price": (total, eta, -rating),
            "eta": (eta, total, -rating),
        }
        for key, score in scores.items():
            if key not in winners or score < winners[key][0]:
                winners[key] = (score, a, b, total, eta)

    for menu in groups.values():
        menu.sort(key=lambda d: (d["price"], d["id"]))
        for d in menu:
            consider(d)
        for a, b in combinations(menu, 2):
            if a["name"].split(" (")[0] != b["name"].split(" (")[0]:
                consider(a, b)

    options = {}
    labels = {"recommended": "Variety", "price": "Cheapest", "eta": "Fastest"}
    if "recommended" in winners and winners["recommended"][2] is None:
        labels["recommended"] = "Top rated"
    for key in dict.fromkeys([request.sort_by, *labels]):
        if key not in winners:
            continue
        _, a, b, total, eta = winners[key]
        items = (
            [{**a, "qty": n}]
            if b is None
            else [{**a, "qty": (n + 1) // 2}, {**b, "qty": n // 2}]
        )
        items.sort(key=lambda d: d["id"])
        signature = [str(shop.uid), shop.version, request.model_dump(), items]
        pid = hashlib.sha256(
            json.dumps(signature, sort_keys=True).encode()
        ).hexdigest()[:20]
        option = options.setdefault(
            pid,
            {
                "id": pid,
                "version": shop.version,
                "labels": [],
                "restaurant": a["restaurant"],
                "restaurant_id": a["restaurant_id"],
                "items": items,
                "total": total,
                "minutes": eta,
                "remaining": None if budget is None else budget - total,
            },
        )
        option["labels"].append(labels[key])
    return {
        "plans": list(options.values()),
        "request": request.model_dump(exclude_defaults=True),
    }


def add_plan(shop, request, plan_id):
    if shop.cart:
        raise Rule(
            "Your cart already has items. Finish or clear it before adding a meal."
        )
    option = next((p for p in plan(shop, request)["plans"] if p["id"] == plan_id), None)
    if not option:
        raise Rule("That meal has changed or expired. Ask for new plans.")
    cart = {d["id"]: d["qty"] for d in option["items"]}
    quote = shop.quote(cart, lock=True)
    if quote["items"] != option["items"]:
        raise Rule("The menu changed. Ask for new plans.")
    # The owner lock is held. Validate the entire basket before the first write.
    for dish, qty in cart.items():
        shop.sql("insert into cart_items values(:uid,:id,:qty)", id=dish, qty=qty)
    shop.cart = cart
    shop.invalidate()
    return {
        "cart": cart,
        "total": quote["total"],
        "minutes": quote["minutes"],
        "version": shop.version,
    }
