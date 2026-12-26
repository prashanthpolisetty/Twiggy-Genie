"""Check planned effects against the locked owner before committing a turn."""

import re

from .commerce import Rule
from .comparison import rank
from .constraints import price_limit
from .dialogue import index

READ = {
    "cart": "get_cart",
    "budget": "get_cart_quote",
    "afford": "get_cart_quote",
    "compare": "search_dishes",
    "allergens": "search_dishes",
    "details": "search_dishes",
    "options": "search_dishes",
}
WRITES = {
    "add_to_cart",
    "remove_from_cart",
    "update_cart_item",
    "clear_cart",
    "add_meal_to_cart",
}


def verify(state):
    if state.get("replay"):
        return {}
    req = state["request"]
    shop = state["shop"]
    action = state["action"]
    calls = state["calls"]
    answer = state["answer"]
    old = state["before"]
    goal = state["objective"]
    expected = goal.get("tool", READ.get(req.kind))
    actual = [c["tool"] for c in calls]
    executed = all(c["status"] == "ok" for c in calls)
    selection = (
        "matched"
        if expected and expected in actual
        else "different"
        if expected and actual
        else "not assessed"
    )
    result = "unverified"
    verified = False
    mutation = any(name in WRITES for name in actual)
    current = shop.cart
    if mutation or action in ("blocked", "refuse"):
        current = dict(
            shop.sql("select dish_id,quantity from cart_items where owner=:uid").all()
        )
    unchanged = current == old and current == shop.cart
    if action in ("blocked", "refuse"):
        if not unchanged:
            raise Rule("The blocked edit could not be verified. Changes rolled back.")
        result = "blocked · cart unchanged" if answer else "unverified"
    elif action == "clarify":
        result = "needs clarification"
    elif action == "review":
        review = shop.pending()
        if (
            unchanged
            and review
            and review["quote"] == shop.quote()
            and review["approvals"] < review["required"]
        ):
            result = "awaiting approval"
    elif mutation:
        verified = (
            goal.get("cart") == current == shop.cart
            and actual == [expected]
            and executed
            and not shop.pending()
        )
        if not verified:
            raise Rule(
                "The requested cart change could not be verified. Changes rolled back."
            )
    elif (
        req.kind in ("cart", "budget", "afford")
        and unchanged
        and actual == [expected]
        and executed
    ):
        items = shop.lines(current)
        total = sum(d["qty"] * d["price"] for d in items)
        cap = shop.limits()["budget"]
        if cap is None:
            cap = price_limit(req.text)
        amounts = [int(x.replace(",", "")) for x in re.findall(r"₹([\d,]+)", answer)]
        if req.kind == "cart":
            verified = amounts == [total] and all(
                f"{d['qty']} × {d['name']}" in answer for d in items
            )
        elif req.kind == "budget" and cap is not None:
            verified = (
                amounts == [total, cap, abs(cap - total)]
                and ("remaining" if cap >= total else "over budget") in answer
            )
        elif req.kind == "afford" and len(items) == 1 and cap is not None:
            cost = total + items[0]["price"]
            verified = amounts == [cost, abs(cap - cost)] and answer.startswith(
                "Yes" if cost <= cap else "No"
            )
    elif state.get("comparison") and unchanged and executed:
        ids = shop.convo["picks"] or sorted(current)
        targets = [ids[index(r, ids)] for r in req.refs] if req.refs else ids
        fresh = {d["id"]: d for d in shop.dishes(ids=targets)}
        balance = shop.limits()["budget"]
        if balance is not None:
            balance -= sum(d["qty"] * d["price"] for d in shop.lines(current))
        if all(k in fresh for k in targets):
            check = rank([fresh[k] for k in targets], req.spec, balance)
            verified = bool(
                check
                and check == state["comparison"]
                and answer.startswith(check["heading"])
                and actual == [expected] * len(targets)
                and [c["parameters"].get("query") for c in calls] == targets
            )
    elif action == "alternative":
        result = "no match"
    if not mutation and not unchanged:
        raise Rule("Unexpected cart change. Changes rolled back.")
    if verified:
        result = "verified"
    return {
        "verification": {
            "objective": result,
            "selection": selection,
            "execution": "no call"
            if not calls
            else "completed"
            if executed
            else "rejected",
            "planned": expected,
        }
    }
