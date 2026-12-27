"""Typed local dialogue acts. Model output never authorizes a mutation."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .comparison import rank
from .constraints import price_limit
from .gemini import Intent
from .language import COUNT, ORDINAL, normalize


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    text: str
    kind: Literal[
        "adjust",
        "deny",
        "unchanged",
        "parse",
        "budget",
        "afford",
        "remove",
        "details",
        "allergens",
        "compare",
        "options",
        "venues",
        "cancel",
        "discard",
        "alternatives",
        "explain",
        "clarify",
        "cart",
    ] = "parse"
    refs: tuple[str, ...] = ()
    target: str = ""
    spec: Intent | None = None


REF = re.compile(r"\b(first|second|third|last|1st|2nd|3rd|d\d{4})\b")
DECLARATION = re.compile(
    r"\b(?:i(?:'m| am)? allergic|my allerg\w*|i have (?:an? )?(?:\w+ ){0,3}allerg\w*|avoid|no|exclude|without|cannot eat|can't eat|free of|allergic to|intolerant|vegan|allergy to)\b"
)
PRICE_CHANGE = re.compile(
    r"\b(?:budget (?:is|to|of|now)|(?:raise|increase|change|set|update|reduce) (?:my |the )?budget|only have|can spend|new budget)\b"
)


def parse(raw):
    t = normalize(raw)
    t = re.sub(
        r"^(?:(?:hey|bro|okay|ok|actually|please|can you|could you|pls|plz)\b[ .!]+)+",
        "",
        t,
    )
    t = re.sub(r"\b(?:plz|pls|please)$", "", t).strip()
    t = re.sub(r"\b(?:dosaa|dossa)\b", "dosa", t)
    t = re.sub(r"\b(?:biriyani|biryni)\b", "biryani", t)
    t = re.sub(r"\b(?:frist|fisrt)\b", "first", t)
    t = re.sub(r"\b(?:secound|seconed)\b", "second", t)
    t = re.sub(r"^go (?:with|for) ", "choose ", t)
    t = re.sub(
        r"^(?:can i get|i'll take|i will take) (?:the )?((?:first|second|third|last|that|this) (?:one|option))$",
        r"add \1",
        t,
    )
    t = re.sub(
        r"^(add|remove|select|choose|order|delete|take out) (.+?)(?: (?:to|from|into|in) (?:my |the )?(?:cart|basket|bag))?$",
        r"\1 \2",
        t,
    )
    t = re.sub(r"^(?:delete|take out) ", "remove ", t)
    t = re.sub(
        r"^(add|choose|select|order|remove) (?:the )?(first|second|third|last|1st|2nd|3rd|this|that|previous)(?: option| dish| item| one)?$",
        r"\1 \2",
        t,
    )
    t = re.sub(r"^(add|choose|select|remove) this$", r"\1 that", t)
    t = re.sub(
        r"^(?:(?:change|set|update|make) )?(?:(?:the |its |my )?(?:qty|quantity)(?: of it)?(?: to)?|just) "
        + COUNT
        + r"(?: portions?)?$",
        r"make it \1",
        t,
    )
    t = re.sub(r"^(?:make it |make that )just ", "make it ", t)
    t = re.sub(
        r"^(?:make it|change it to|for) " + COUNT + r" (?:person|people)\b",
        r"for \1 people",
        t,
    )
    t = re.sub(
        r"^(?:i only have|i can spend|my budget is|change my budget to|set my budget to|increase my budget to|budget is|new budget) (?:rs\.? |₹)?(\d+)$",
        r"budget is ₹\1",
        t,
    )
    t = re.sub(
        r"^(?:show|view|see) (?:my |the )?(?:orders|order history)$", "my orders", t
    )
    t = re.sub(
        r"^(clear|empty|show|view) (?:my |the )?(?:cart|bag|basket)$", r"\1 cart", t
    )
    # Reapply aliases after stripping conversational prefixes.
    t = normalize(t)
    refs = tuple(dict.fromkeys(REF.findall(t)))

    def route(kind, target=""):
        return Request(kind=kind, text=t, refs=refs, target=target)

    if re.search(
        r"\b(?:i am|i'm|i have|my)\b.*\b(?:allergy|allergies|allergic|intolerance)\b", t
    ):
        return route("parse")
    if DECLARATION.search(t) or re.search(
        r"\b(?:peanut|dairy|soy|egg|nut|sesame|gluten)[ -]free\b", t
    ):
        return route("parse")
    if re.fullmatch(
        r"(?:cancel (?:that|this|my) request|i changed my mind|never mind|nevermind|forget it)",
        t,
    ):
        return route("discard")
    if re.fullmatch(
        r"cancel (?:my |the )?(?:(?:latest|last|most recent) )?order(?: [a-f0-9-]{36})?",
        t,
    ):
        return route("cancel")
    if re.fullmatch(
        r"(?:show cart|view cart|my cart|what(?:'s| is) in my cart|cart total|how much is (?:my |the )?(?:cart|total))",
        t,
    ):
        return route("cart")
    if re.search(
        r"\b(?:afford (?:another|one more)|enough for (?:another|one more))\b", t
    ):
        return route("afford")
    if re.search(
        r"\b(?:remaining|left|balance|money left|budget left|leftover)\b", t
    ) and re.search(r"budget|money|how much|balance|remaining|₹", t):
        return route("budget")
    if re.fullmatch(
        r"(?:show|repeat|list)(?: me)? (?:the |my )?(?:last |previous |same )?(?:options|recommendations|suggestions)(?: again)?",
        t,
    ):
        return route("options")
    if re.search(
        r"\b(?:compare|difference|better|best rated|higher rating|which (?:one |is |has |arrives ))",
        t,
    ) and (refs or re.search(r"\b(?:options|these|those|one|them|which)\b", t)):
        return route("compare")
    if re.search(
        r"\b(?:contain\w*|allergens?|allergies|ingredients?|have (?:any )?(?:peanuts?|dairy|gluten|egg|soy))\b",
        t,
    ) and re.search(
        r"\b(?:does|do|what|which|show|list|contains?|tell|is|are|has)\b", t
    ):
        return route("allergens")
    if re.search(
        r"\b(?:details|tell me about|delivery time|how long|eta|how spicy|how much does|what about (?:the )?(?:rating|price)|what is in)\b",
        t,
    ):
        return route("details")
    if re.fullmatch(
        r"(?:what (?:does|is)|explain|how (?:do you|is)) .+", t
    ) and re.search(
        r"\b(?:jain|eggetarian|vegetarian|spice level|allergen labels|group meals?)\b",
        t,
    ):
        return route("explain")
    if re.fullmatch(
        r"(?:find|show|list|search|recommend|suggest)?(?: me)? ?(?:the |some |open |nearby |best )*(?:[a-z]+ ){0,2}restaurants?(?: near me)?",
        t,
    ) and not re.search(r"\b(?:veg|vegetarian|jain|spicy|same|different)\b", t):
        return route("venues")
    if re.fullmatch(
        r"(?:show (?:me )?)?(?:something else|something different|another (?:one|dish|option)|alternatives?|other options|same restaurant (?:but )?(?:a )?different dish|something less spicy|less spicy|milder|make it within my budget|anything else)",
        t,
    ):
        return route("alternatives")
    if t.startswith("remove ") and not re.fullmatch(
        r"remove (?:d\d{4}|it|that|first|second|third|last|1st|2nd|3rd)", t
    ):
        return route("remove", re.sub(r"^(?:the |my )", "", t[7:]))
    return route("parse")


def index(ref, ids):
    if ref == "last":
        return len(ids) - 1
    if ref.upper() in ids:
        return ids.index(ref.upper())
    return ORDINAL.get(ref, -1)


def describe(d):
    tags = ", ".join(d["allergens"]) or "none listed"
    return f"{d['restaurant']} · {d['name']} ({d['id']}) · ₹{d['price']} · {d['rating']}/5 · {d['eta']} min · {d['veg_type']} · spice {d['spice_level']}/5 · allergens {tags}."


def advice(d, limits, qty):
    left = limits["budget"]
    parts = [f"{d['rating']}/5", f"{d['eta']} min", d["veg_type"]]
    if left is not None:
        parts.append(
            f"₹{left - d['price'] * qty} left after {qty} portion"
            + ("s" if qty != 1 else "")
        )
    return " · ".join(parts)


async def handle(req, s, mem, tool, reply, expect):
    kind, t = req.kind, req.text
    if kind in {"parse", "venues", "alternatives"}:
        return None

    def ask(text):
        return reply(text, action="clarify")

    if kind == "deny":
        return reply(
            "I can’t bypass ordering rules. Only you can approve checkout.",
            action="refuse",
        )
    if kind == "unchanged":
        return reply("I kept the same choices, cart and filters.")
    if kind == "clarify":
        if len(req.refs) > 1 or (s.convo["picks"] and not s.cart):
            return ask(
                "I haven’t added anything. Which option do you mean? Give one position or dish ID."
            )
        if s.cart:
            return ask(
                "Your cart is unchanged. Should I keep the item, change the quantity or remove it?"
            )
        return ask("Which item and action do you want?")
    if kind == "explain":
        if "jain" in t:
            return reply(
                "I use the restaurant’s Jain-friendly tag and require a vegetarian dish. Check individual ingredients with the restaurant."
            )
        if "group" in t:
            return reply(
                "A group meal uses one portion per person from a single restaurant, with shared limits and a total budget."
            )
        if "spice" in t:
            return reply(
                "Menu spice runs from 0 to 5. Spicy searches use levels 4 and 5."
            )
        return reply(
            "Vegetarian excludes egg. Eggetarian includes vegetarian and egg dishes. Missing allergen tags cannot establish safety."
        )
    if kind == "discard":
        if s.pending():
            s.invalidate()
        return reply(
            "I stopped that request and kept your cart and restrictions.",
            action="discarded",
        )
    if kind == "cancel":
        orders = (await tool("list_orders"))["orders"]
        if not orders:
            return reply("You have no orders to cancel.", action="blocked")
        oid = t.split()[-1]
        if len(oid) != 36:
            if len(orders) > 1 and not re.search("last|latest|most recent", t):
                return ask(
                    "Which order? Say “cancel my latest order” or choose it in My orders."
                )
            oid = orders[0]["id"]
        await tool("cancel_order", order_id=oid)
        return reply("Order cancelled.", action="cancelled")
    if kind in {"cart", "budget", "afford"}:
        q = await tool("get_cart_quote" if kind != "cart" else "get_cart")
        total = q["total"]
        if kind == "cart":
            lines = ", ".join(f"{d['qty']} × {d['name']}" for d in q["items"])
            return reply(
                (
                    q["items"][0]["restaurant"] + " · " + lines
                    if lines
                    else "Your cart is empty."
                )
                + f" Total ₹{total}."
            )
        mentioned = price_limit(t)
        budget = q["limits"]["budget"]
        if budget is None:
            budget = mentioned
        if budget is None:
            return ask(f"Your cart totals ₹{total}. What total budget should I use?")
        left = budget - total
        if kind == "budget":
            return reply(
                f"Cart ₹{total} of ₹{budget}. "
                + (f"₹{left} remaining." if left >= 0 else f"₹{-left} over budget.")
            )
        if len(q["items"]) != 1:
            return ask("Which cart item would you like another portion of?")
        d = q["items"][0]
        if d["qty"] >= 99:
            return reply("This item has reached the quantity limit.", action="blocked")
        return reply(
            ("Yes" if left >= d["price"] else "No")
            + f". Another portion would total ₹{total + d['price']}, "
            + (
                f"leaving ₹{left - d['price']}."
                if left >= d["price"]
                else f"₹{d['price'] - left} over budget."
            )
        )
    if kind == "remove":
        lines = s.lines(s.cart)
        matches = [
            d
            for d in lines
            if all(w.rstrip("s") in d["name"].lower() for w in req.target.split())
        ]
        if len(matches) != 1:
            return ask(
                "Which cart item should I remove? "
                + ", ".join(d["id"] + " " + d["name"] for d in lines)
            )
        expect("remove_from_cart", matches[0]["id"])
        await tool("remove_from_cart", dish_id=matches[0]["id"])
        return reply(f"Removed {matches[0]['name']}.")
    ids = s.convo["picks"] or sorted(s.cart)
    if not ids:
        return ask("Which dish? Search for a dish first or choose one from the menu.")
    positions = [index(r, ids) for r in req.refs]
    if not positions:
        positions = list(range(len(ids)))
        if (
            kind in {"details", "allergens"}
            and len(ids) > 1
            and not re.search("time|eta|how long", t)
        ):
            if mem.get("focus") in ids:
                positions = [ids.index(mem["focus"])]
            else:
                return ask("Which option? Say first, second or last.")
    if any(i < 0 or i >= len(ids) for i in positions):
        return ask("Which of the displayed options do you mean?")
    items = []
    for i in positions:
        result = await tool("search_dishes", query=ids[i])
        d = next((d for d in result["items"] if d["id"] == ids[i]), None)
        if not d:
            return reply(
                "That option is no longer available within your limits. Ask for fresh options.",
                action="blocked",
            )
        items.append(d)
    if kind == "options" and len(items) > 0:
        return reply(
            "\n".join(f"{i}. {describe(d)}" for i, d in enumerate(items, 1))
            + "\nMissing labels don’t guarantee allergen safety.",
            action="info",
        )
    if kind == "compare" and len(items) < 2:
        return ask("Which two options should I compare?")
    lines = [describe(d) for d in items]
    comparison = None
    if kind == "compare":
        balance = s.limits()["budget"]
        if balance is not None:
            balance -= sum(d["qty"] * d["price"] for d in s.lines(s.cart))
        comparison = rank(items, req.spec, balance)
        if not comparison:
            return {
                **ask(
                    "Which should I compare — price, spice, rating, delivery or dietary labels? I need a clear criterion and complete menu data.\n"
                    + "\n".join(lines)
                    + "\nMissing labels don’t guarantee allergen safety."
                ),
                "focus": None,
            }
        lines.insert(0, comparison["heading"])
    lines.append("Missing labels don’t guarantee allergen safety.")
    return {
        **reply("\n".join(lines), action="info"),
        "focus": (comparison["ids"][0] if len(comparison["ids"]) == 1 else None)
        if comparison
        else items[0]["id"]
        if len(items) == 1
        else mem.get("focus"),
        "comparison": comparison,
    }


def safe_args(kwargs):
    from .constraints import DISHES, VENUE

    clean = {}
    for key, val in kwargs.items():
        if key == "request":
            clean[key] = safe_args(val)
        elif key == "query":
            if (
                val.lower() in DISHES
                or VENUE.fullmatch(val.lower())
                or re.fullmatch(r"[Dd]\d{4}", val)
            ):
                clean[key] = val
        elif key in {
            "quantity",
            "guests",
            "dish_id",
            "replacement_id",
            "restaurant_id",
            "spicy",
            "sort_by",
            "meal_period",
            "max_price",
            "max_spice",
            "max_eta",
            "diet",
            "min_rating",
        }:
            clean[key] = val
        elif key == "cuisine":
            from .commerce import CUISINES

            if val in CUISINES:
                clean[key] = val
    return clean


def snapshot(state):
    import time

    s = state["shop"]
    req = state["request"]
    old = s.convo["messages"][-1].get("memory", {}) if s.convo["messages"] else {}
    action = state["action"]
    search = state.get("search", {})
    calls = state["calls"]
    op = calls[-1]["tool"] if calls else action
    kind = req.kind if req.kind != "parse" else state["objective"].get("tool", op)
    if op == "remove_from_cart":
        kind = op
    if req.kind == "adjust":
        kind = "update_cart_item"
    if action == "review":
        kind = "checkout"
    if action == "refuse":
        kind = "refuse"
    if action == "discarded":
        kind = "discard"
    if action == "meal_added":
        kind = "add_meal_to_cart"
    if kind == "clarify" and req.kind == "parse" and req.text.startswith("add "):
        kind = "add_to_cart"
    if action == "clarify" and "quantity" in state.get("memory", {}):
        kind = "update_cart_item"
    keep = action in {"reply", "blocked", "info", "clarify"} and not search
    meal = search.get("meal") or (old.get("meal") if keep and not s.cart else None)
    ids = [d["id"] for d in state["picks"]] or (s.convo["picks"] if keep else [])
    focus = (
        state.get("focus")
        if req.kind == "compare"
        else state.get("focus") or (old.get("focus") if keep else None)
    )
    items = s.lines(s.cart)
    total = sum(d["price"] * d["qty"] for d in items)
    limits = s.limits()
    remaining = limits["budget"] - total if limits["budget"] is not None else None
    pending = s.pending()
    selected = next((d for d in items if d["id"] == focus), None)
    if focus and not selected and focus not in ids:
        focus = None
    if focus and not selected:
        selected = next(
            (
                d
                for m in reversed(s.convo["messages"])
                for d in m.get("picks", [])
                if d["id"] == focus
            ),
            None,
        )
    if not selected and len(items) == 1:
        selected = items[0]
    fields = meal or search or (old.get("filters", {}) if keep else {})
    mem = {
        "intent": kind,
        "previous": old.get("intent"),
        "city": s.p["city"],
        "limits": limits,
        "remaining": remaining,
        "meal": meal,
        "filters": safe_args(fields),
        "guests": meal.get("guests") if meal else 1,
        "recommendations": ids,
        "focus": focus,
        "restaurant": selected["restaurant_id"]
        if selected
        else fields.get("restaurant_id"),
        "cart_version": s.version,
        "cart_items": list(s.cart),
        "pending_review": bool(pending),
        "plan_ids": [p["id"] for p in state["plans"]]
        or (old.get("plan_ids", []) if meal and keep else []),
        "pending": kind if action == "clarify" else None,
        **state.get("memory", {}),
    }
    if action == "clarify" and req.kind == "remove" and s.cart:
        mem["pending"] = "remove"
        mem["pending_version"] = s.version
    if req.kind == "allergens" and action == "clarify":
        mem["pending"] = "details"
    status = {
        "blocked": "blocked",
        "refuse": "blocked",
        "clarify": "clarification",
        "alternative": "no match",
    }.get(action, "success")
    checked = op in {
        "add_to_cart",
        "update_cart_item",
        "remove_from_cart",
        "clear_cart",
        "add_meal_to_cart",
        "request_confirmation",
        "get_cart",
        "get_cart_quote",
        "plan_meal",
        "search_dishes",
        "get_menu",
    }
    guard = (
        "Rejected"
        if status == "blocked"
        else ("Commerce rules checked" if checked else "No purchase validation")
    )
    msg = state["message"]
    if re.search(
        r"@|https?:|(?:\d[ -]?){7,}|[A-Za-z0-9_-]{22,}|password|passphrase|token|secret|key\b|otp|bearer|address|road\b|street\b|phone|email",
        msg,
        re.IGNORECASE,
    ):
        msg = "[private request]"
    if any(
        sensitive and sensitive.casefold() in msg.casefold()
        for sensitive in [s.p["address"], s.user.get("email")]
    ):
        msg = "[private request]"
    verification = state["verification"]
    if status == "success":
        status = verification["objective"]
    activity = {
        **verification,
        "comparison": state.get("comparison"),
        "request": msg,
        "intent": kind,
        "references": list(req.refs),
        "constraints": limits,
        "calls": calls,
        "guard": guard,
        "status": status,
        "mode": state["mode"],
        "ms": round((time.perf_counter() - state["start"]) * 1000, 1),
        "total": total,
        "remaining": remaining,
        "result": state["answer"][:250]
        if msg != "[private request]"
        else "[private result]",
    }
    return mem, activity, ids
