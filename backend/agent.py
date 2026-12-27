"""LangGraph interprets typed actions. A bounded action router is the only tool caller."""

import asyncio
import json
import os
import re
import time
from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from mcp.server.fastmcp.exceptions import ToolError

from . import dialogue as dialog
from .commerce import ALLERGENS, CUISINES, Rule, Shop
from .constraints import DISHES, VENUE, exclusions, price_limit
from .gemini import Gemini, Intent
from .language import (
    COUNT,
    EDIT,
    MEAL_COUNT,
    NUMS,
    ORDINAL,
    PEOPLE,
    PICK_PLAN,
    REPLACE_SELECTION,
    RESIZE,
    SET_LINE,
    SWAP,
    direct,
    number,
)
from .semantics import fallback, local, model_message, proposal
from .timing import current_period, matches
from .tools import invoke
from .verification import verify

KEY = None if os.getenv("TWIGGY_OFFLINE") == "1" else os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
BACKUP = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.8-flash")
provider = Gemini()


class Turn(TypedDict, total=False):
    context: dict
    comparison: dict | None
    before: dict
    objective: dict
    verification: dict
    open_shop: Callable[[], Shop]
    shop: Shop
    message: str
    intent: Intent
    mode: str
    answer: str
    picks: list
    plans: list
    plan_id: str | None
    search: dict
    action: str
    trace: list
    request: dialog.Request
    calls: list
    start: float
    focus: str | None
    activity: dict
    request_id: str | None
    replay: bool
    memory: dict


async def understand(state):
    text = state["message"]
    intent = Intent()
    mode = "Offline parser"
    ctx = state.get("context", {})
    request = local(dialog.parse(text), ctx)
    normalized = request.text
    if (
        request.kind != "parse"
        and not (request.kind == "compare" and not request.spec)
        or request.spec is not None
        or direct(normalized)
        or re.search(r"\b(?:one|1) person\b", normalized)
        or normalized in {"anything cheaper", "order history", "plan a meal"}
        or normalized in (*ORDINAL, "last")
        or normalized in DISHES
        or re.fullmatch(
            r"(?:(?:spicy|veg|vegetarian|jain) )*(?:veg|jain|lunch|dinner|dosa|biryani|thali|rice|paneer)"
            r"(?: (?:under|within|below) ₹?\s*\d+)?(?: (?:in|within) \d+ min(?:utes)?)?"
            r"(?: (?:no|without) (?:peanuts?|gluten|soy|dairy|eggs?))?",
            normalized,
        )
    ):
        mode = "Local command"
    elif (
        KEY
        and not ctx.get("private")
        and not re.search(
            r"@|https?://|(?:\d[ -]?){8,}|(?:password|api key|bearer|otp)\b",
            text,
            re.IGNORECASE,
        )
    ):
        intent, mode = await provider.extract(
            KEY, MODEL, BACKUP, model_message(text, ctx)
        )
        if intent.dietary_constraints:
            dietary = set(intent.dietary_constraints)
            diets = dietary & {"veg", "nonveg", "jain"}
            if len(diets) == 1 and intent.diet == "any":
                intent.diet = next(iter(diets))
            if intent.diet == "jain":
                dietary.discard("veg")
            intent.allergies = sorted(set(intent.allergies) | (dietary - {intent.diet}))
        if intent.delivery_constraints is not None:
            intent.minutes = (
                min(intent.minutes, intent.delivery_constraints)
                if intent.minutes is not None
                else intent.delivery_constraints
            )
        # Explicit venue requests have a local entity. Do not reinterpret the
        # business name as a dish or a reference to earlier recommendations.
        if VENUE.search(normalized) and re.search(
            r"\b(?:recommend\w*|menu|show|list|find)\b", normalized
        ):
            intent = intent.model_copy(
                update={
                    "action": "search",
                    "clarification_required": False,
                    "dish": "",
                    "cuisine": "",
                }
            )
        if mode.startswith("Gemini") and request.kind != "compare":
            request = proposal(request, intent, ctx)
        if (
            request.kind == "compare"
            and not request.spec
            and intent.action == "compare"
            and re.search(
                r"price|cost|cheap|expensive|spic|rating|rated|time|deliver|speed",
                normalized,
            )
        ):
            request = request.model_copy(update={"spec": intent})
    if (
        mode.startswith("Offline")
        and request.kind == "parse"
        and not ctx.get("private")
    ):
        request = fallback(request, ctx)
    shop = state["open_shop"]()
    return {
        "mode": mode,
        "request": request,
        "calls": [],
        "intent": intent,
        "trace": [],
        "picks": [],
        "plans": [],
        "shop": shop,
        "before": dict(shop.cart),
        "objective": {},
    }


async def decide(state):
    s = state["shop"]
    intent = state["intent"]
    if state.get("request_id"):
        # The account cart lock also serializes retries from other connections.
        for past in reversed(s.convo["messages"]):
            if past.get("request_id") == state["request_id"]:
                return {
                    "replay": True,
                    "action": "replay",
                    "answer": "That request was already processed. Your cart is unchanged.",
                    "activity": {"intent": "replay", "status": "ignored", "calls": []},
                    "memory": s.convo["messages"][-1].get("memory", {}),
                }
    req = state["request"]
    t = req.text
    trace = []
    last = s.convo["messages"][-1] if s.convo["messages"] else {}
    mem = last.get("memory", {})
    prior_meal = mem.get("meal") or last.get("search", {}).get("meal")
    if s.cart:
        prior_meal = None
    if mem.get("plan_ids") and not last.get("plans"):
        last = next((m for m in reversed(s.convo["messages"]) if m.get("plans")), last)
    resize = RESIZE.fullmatch(t) if prior_meal else None
    previous = (
        next(
            (
                m.get("search", {})
                for m in reversed(s.convo["messages"])
                if m.get("picks")
            ),
            {},
        )
        if s.convo["picks"]
        else {}
    )

    def expect(name, key=None, qty=0, replacement=None, meal=None):
        planned = dict(state["before"])
        if meal is not None:
            planned = {d["id"]: d["qty"] for d in meal}
        elif name == "clear_cart":
            planned = {}
        elif name == "add_to_cart":
            planned[key] = planned.get(key, 0) + qty
        elif key:
            planned.pop(key, None)
            if qty:
                planned[replacement or key] = qty
        state["objective"].update(tool=name, cart=planned)

    async def tool(name, **kwargs):
        trace.append(name)
        call = {
            "tool": name,
            "parameters": dialog.safe_args(kwargs),
            "status": "blocked",
        }
        state["calls"].append(call)
        start = time.perf_counter()
        try:
            result = await invoke(s, name, **kwargs)
            call["status"] = "ok"
            if "items" in result:
                call["count"] = len(result["items"])
            if "plans" in result:
                call["count"] = len(result["plans"])
            return result
        finally:
            call["ms"] = round((time.perf_counter() - start) * 1000, 1)

    def reply(text, picks=None, action="reply"):
        return {"answer": text, "picks": picks or [], "trace": trace, "action": action}

    def clarify():
        return reply(
            "Which dish would you like? Tell me a cuisine, budget or dish name.",
            action="clarify",
        )

    def cart_line(arg):
        keys = sorted(s.cart)
        if arg == "last" and keys:
            return keys[-1]
        if arg.upper() in s.cart:
            return arg.upper()
        if arg in ORDINAL and ORDINAL[arg] < len(keys):
            return keys[ORDINAL[arg]]
        if arg in ("it", "that"):
            if len(keys) == 1:
                return keys[0]
            if mem.get("cart_version") == s.version and mem.get("focus") in keys:
                return mem["focus"]
        return None

    def ask_line():
        if not s.cart:
            return reply(
                "Your cart is empty. What would you like to add?", action="clarify"
            )
        return reply(
            "Which cart item? Give its dish ID or say first, second or third in cart order.",
            action="clarify",
        )

    try:
        ctx = state.get("context", {})
        if ctx and (
            ctx["version"] != s.version
            or ctx["picks"] != s.convo["picks"]
            or ctx["focus"] != mem.get("focus")
        ):
            return reply(
                "Your cart or options changed. Which item do you mean now?",
                action="clarify",
            )
        if state["mode"] == "Gemini · blocked":
            return reply(
                "I can help with food searches and your cart. Please rephrase your request.",
                action="refuse",
            )
        if t == "what should i eat now":
            period = current_period()
            quote = s.quote()
            cap = s.limits()["budget"]
            params = {"meal_period": period}
            if cap is not None:
                params["max_price"] = max(0, cap - quote["total"])
            if quote["items"]:
                params["restaurant_id"] = quote["items"][0]["restaurant_id"]
            state["objective"]["tool"] = "search_dishes"
            items = (await tool("search_dishes", **params))["items"][:3]
            hindi = state["message"].lower().strip().startswith(("abhi", "अभी"))
            if not items:
                return reply(
                    "Abhi aapki limits mein koi option nahi mila." if hindi else
                    "No matching picks right now. I kept your cart and limits unchanged.",
                    action="alternative",
                )
            # Preserve the same visual order used by the grouped option cards.
            groups = {}
            for item in items:
                groups.setdefault(item["restaurant_id"], []).append(item)
            items = [item for group in groups.values() for item in group]
            best = items[0]
            fits = matches(best, period)
            if hindi:
                lead = f"Abhi {period} ke liye" if fits else "Aapki limits ke hisaab se"
                line = f"{lead} {best['name']} try karo. ₹{best['price']} mein, lagbhag {best['eta']} min."
            else:
                lead = f"My {period} pick" if fits else f"An available alternative for {period}"
                line = f"{lead} in {s.p['city']} is {best['name']} at ₹{best['price']}, about {best['eta']} min."
            return {
                **reply(line, items, "recommend"),
                "search": {"quantity": 1, **params},
            }
        if req.kind == "adjust":
            key = cart_line(req.target)
            if not key:
                return ask_line()
            n = req.spec.quantity
            current = s.cart[key]
            qty = {
                "increase": current + n,
                "decrease": current - n,
                "multiply": current * n,
                "set": n,
            }[req.spec.quantity_operation]
            if qty < 1 or qty > 99:
                return reply(
                    "Choose 1 to 99 portions, or explicitly remove the item. Your cart is unchanged.",
                    action="blocked",
                )
            expect("update_cart_item", key, qty)
            await tool("update_cart_item", dish_id=key, quantity=qty)
            return {
                **reply(
                    f"Updated {key} from {current} to {qty} portions. Cart total ₹{s.quote()['total']}."
                ),
                "focus": key,
            }
        if re.fullmatch(
            r"(?:yes|confirm|checkout|check out|place order|order now|review order|pay)[.!]?",
            t,
        ):
            if not s.cart:
                return clarify()
            if not s.pending():
                expect("request_confirmation")
                await tool("request_confirmation")
            return reply(
                "Review your cart and delivery details. Only you can approve the order.",
                action="review",
            )
        if (
            req.kind in ("compare", "details", "options")
            and prior_meal
            and mem.get("plan_ids")
        ):
            state["objective"]["tool"] = "plan_meal"
            fresh = (await tool("plan_meal", request=prior_meal))["plans"]
            if [p["id"] for p in fresh] != mem["plan_ids"]:
                return reply(
                    "Those plans have changed. Ask for new options.", action="blocked"
                )
            if req.kind == "compare" and (
                not req.spec
                or req.spec.comparison_attribute not in ("price", "eta")
                or req.spec.comparison_direction not in ("min", "max")
            ):
                return reply(
                    "For meal plans I can compare total price or delivery time. Which do you prefer?",
                    action="clarify",
                )
            metric = (
                "minutes"
                if req.spec and req.spec.comparison_attribute == "eta"
                else "total"
            )
            high = req.spec and req.spec.comparison_direction == "max"
            best = (max if high else min)(p[metric] for p in fresh)
            lines = [
                f"{i}. {p['restaurant']} · ₹{p['total']} · {p['minutes']} min"
                + (
                    " · "
                    + (
                        ("slowest" if high else "fastest")
                        if metric == "minutes"
                        else ("highest total" if high else "lowest total")
                    )
                    if p[metric] == best
                    else ""
                )
                for i, p in enumerate(fresh, 1)
            ]
            return reply("\n".join(lines), action="info")
        response = await dialog.handle(req, s, mem, tool, reply, expect)
        if response is not None:
            return response
        if t in (*ORDINAL, "last"):
            if (
                mem.get("pending") in ("remove", "quantity")
                and mem.get("cart_version") != s.version
            ):
                return reply(
                    "The cart changed. Which item do you mean now?", action="clarify"
                )
            if mem.get("pending") == "remove":
                t = "remove " + t
            if mem.get("pending") == "quantity":
                t = f"set the {t} item to {mem['quantity']}"
            if mem.get("pending") == "add":
                t = "add " + t
            if mem.get("pending") == "details":
                return await dialog.handle(
                    dialog.Request(kind="details", text=t, refs=(t,)),
                    s,
                    mem,
                    tool,
                    reply,
                    expect,
                )
        selection = PICK_PLAN.fullmatch(t)
        if selection or (
            last.get("plans")
            and re.fullmatch(
                r"(?:add|choose|select) (?:the )?(?:first|second|third|last)(?: one| plan| option)?",
                t,
            )
        ):
            offered = last.get("plans", [])
            pos = (
                int(selection[1]) - 1
                if selection
                else dialog.index(re.search(r"first|second|third|last", t)[0], offered)
            )
            if (
                not prior_meal
                or not 0 <= pos < len(offered)
                or (state.get("plan_id") and state["plan_id"] != offered[pos]["id"])
            ):
                return reply(
                    "That plan is no longer active. Ask for new meal options.",
                    action="blocked",
                )
            expect("add_meal_to_cart", meal=offered[pos]["items"])
            added = await tool(
                "add_meal_to_cart", request=prior_meal, plan_id=offered[pos]["id"]
            )
            return reply(
                f"Added {sum(added['cart'].values())} portions from {offered[pos]['restaurant']} for ₹{added['total']}. Review the cart when you’re ready.",
                action="meal_added",
            )
        if t in ("clear cart", "empty cart"):
            expect("clear_cart")
            await tool("clear_cart")
            return reply("I emptied your cart.")
        if t in ("my orders", "order history", "order status", "track my order"):
            orders = (await tool("list_orders"))["orders"]
            return reply(
                "\n".join(
                    f"{o['items'][0]['restaurant']} · ₹{o['total']} · {o['status']}"
                    for o in orders[:5]
                )
                if orders
                else "You have no orders yet."
            )
        if t in ("show cart", "my cart", "view cart"):
            q = await tool("get_cart")
            return reply(
                f"Your cart has {sum(q['cart'].values())} items totalling ₹{q['total']}."
            )
        if t == "discard review":
            if not s.pending():
                return reply("There is no open review.")
            s.invalidate()
            return reply("Review discarded. Your cart is unchanged.")
        if t in (
            "my usual",
            "my usual order",
            "order my usual",
            "what did i order last time",
            "reorder",
            "order again",
            "repeat my last order",
        ):
            orders = (await tool("list_orders"))["orders"]
            last = next(
                (
                    o
                    for o in orders
                    if o["status"] != "Cancelled" and o["city"] == s.p["city"]
                ),
                None,
            )
            if not last:
                return reply(
                    "I found no previous orders here. Which dish should I look for?",
                    action="clarify",
                )
            menu = (
                await tool("get_menu", restaurant_id=last["items"][0]["restaurant_id"])
            )["items"]
            ordered = {d["id"] for d in last["items"]}
            items = [d for d in menu if d["id"] in ordered][:3]
            if not items:
                return reply(
                    "Your last order has no eligible items right now. Would you like a different meal?",
                    action="alternative",
                )
            return reply(
                "From your last order here, these dishes still match your current limits. Choose one to add a single portion at today’s price.",
                items,
                "recommend",
            )
        swap = SWAP.fullmatch(t)
        if swap:
            key = cart_line(swap[1])
            if not key:
                return ask_line()
            cart = await tool("get_cart")
            old = next(d for d in cart["items"] if d["id"] == key)
            menu = (await tool("get_menu", restaurant_id=old["restaurant_id"]))["items"]
            cheaper = sorted(
                (
                    d
                    for d in menu
                    if d["id"] not in s.cart
                    and d["price"] < old["price"]
                    and d["veg_type"] in ("veg", old["veg_type"])
                ),
                key=lambda d: (d["price"], -d["rating"], d["id"]),
            )
            if not cheaper:
                return reply(
                    "There are no cheaper eligible replacements here. Your cart is unchanged.",
                    action="alternative",
                )
            return {
                **reply(
                    f"Replace {old['qty']} × {old['name']} (₹{old['price']} each)? Pick a replacement or say “choose the first one”. Your cart has not changed.",
                    cheaper[:3],
                    "recommend",
                ),
                "search": {
                    "replace_id": key,
                    "version": cart["version"],
                    "quantity": old["qty"],
                },
            }
        chosen = REPLACE_SELECTION.fullmatch(t)
        if chosen:
            if (
                chosen[1].upper() != previous.get("replace_id")
                or chosen[2].upper() not in s.convo["picks"]
            ):
                return reply(
                    "That replacement is no longer active. Ask for fresh options.",
                    action="blocked",
                )
            t = "choose " + chosen[2]
        edit = None if resize else SET_LINE.fullmatch(t)
        if edit:
            key = cart_line(edit[1])
            if not key:
                return {
                    **ask_line(),
                    "memory": {
                        "pending": "quantity" if s.cart else None,
                        "quantity": number(edit[2]),
                    },
                }
            qty = number(edit[2])
            expect("update_cart_item", key, qty)
            await tool("update_cart_item", dish_id=key, quantity=qty)
            return reply(
                f"Updated {key} to {qty}. Cart total ₹{s.quote()['total']}."
                if qty
                else "Item removed."
            )
        m = None if resize else EDIT.fullmatch(t)
        if m:
            verb, arg = m.groups()
            if verb == "remove":
                key = cart_line(arg)
                if not key:
                    return ask_line()
                expect("remove_from_cart", key)
                await tool("remove_from_cart", dish_id=key)
                return reply("Item removed.")
            if verb in ("make it", "make that", "quantity"):
                qty = number(arg)
                if len(s.cart) != 1 or qty is None:
                    return {
                        **ask_line(),
                        "memory": {"pending": "quantity", "quantity": qty},
                    }
                expect("update_cart_item", next(iter(s.cart)), qty)
                await tool("update_cart_item", dish_id=next(iter(s.cart)), quantity=qty)
                return reply(
                    f"Quantity updated to {qty}. Cart total ₹{s.quote()['total']}."
                    if qty
                    else "Item removed."
                )
            if number(arg) is not None:
                return clarify()
            explicit = arg.startswith("d")
            if explicit:
                key = arg.upper()
            else:
                ids = s.convo["picks"]
                if arg in ("it", "that", "previous"):
                    if mem.get("focus") in ids:
                        key = mem["focus"]
                    elif len(ids) == 1:
                        key = ids[0]
                    else:
                        return {
                            **reply(
                                "Which option should I add? Say first, second or last.",
                                action="clarify",
                            ),
                            "memory": {"pending": "add"},
                        }
                else:
                    pos = dialog.index(arg, ids)
                    if not 0 <= pos < len(ids):
                        return clarify()
                    key = ids[pos]
                before = next(
                    (
                        d
                        for m in reversed(s.convo["messages"])
                        for d in m.get("picks", [])
                        if d["id"] == key
                    ),
                    None,
                )
                current = s.dishes(ids=[key], lock=True)
                if (
                    not current
                    or not before
                    or any(
                        current[0][k] != before.get(k)
                        for k in (
                            "name",
                            "price",
                            "restaurant_id",
                            "allergens",
                            "veg_type",
                            "open",
                            "eta",
                        )
                    )
                ):
                    return reply(
                        "That option has changed. Ask for fresh suggestions.",
                        action="blocked",
                    )
            if previous.get("replace_id") and verb in ("choose", "select"):
                if key not in s.convo["picks"]:
                    return clarify()
                expect(
                    "update_cart_item",
                    previous["replace_id"],
                    previous["quantity"],
                    key,
                )
                updated = await tool(
                    "update_cart_item",
                    dish_id=previous["replace_id"],
                    replacement_id=key,
                    quantity=previous["quantity"],
                    version=previous["version"],
                )
                return reply(
                    f"Replaced the item. You saved ₹{updated['saved']}. New total ₹{updated['total']}.",
                    action="replaced",
                )
            if previous.get("replace_id") and not explicit:
                return reply(
                    "To replace the item, say “choose the first one”. To add separately, use its dish ID."
                )
            if verb in ("choose", "select") and key not in s.convo["picks"]:
                return clarify()
            count = 1 if explicit else previous.get("quantity", 1)
            expect("add_to_cart", key, count)
            await tool("add_to_cart", dish_id=key, quantity=count)
            q = s.quote()
            item = next(d for d in q["items"] if d["id"] == key)
            return {
                **reply(
                    f"Added {count} × {item['name']} from {item['restaurant']}. Cart total ₹{q['total']}."
                ),
                "focus": key,
            }
        if t in ("something nice", "something", "hello", "hi"):
            return clarify()
        x = dict(s.p["extra"])
        diets = set(x.get("diets", []))
        if re.search(r"\bjain\b", t):
            diets.add("jain")
        if re.search(r"\b(vegetarian|shakahari|veg)\b", re.sub(r"non[ -]?veg", "", t)):
            diets.add("veg")
        if re.search(
            r"\b(?:no|avoid|without|exclude|not)\s+non[ -]?veg(?:etarian)?\b", t
        ):
            diets.add("veg")
        elif re.search(r"\bnon[ -]?veg(?:etarian)?\b", t) or intent.diet == "nonveg":
            diets.add("meat_only")
        if re.search(r"\beggetarian\b", t):
            diets.add("egg")
        if intent.diet in ("veg", "egg", "jain"):
            diets.add(intent.diet)
        if diets:
            x["diets"] = sorted(diets)
        allergies = set(x.get("allergies", [])) | set(intent.allergies)
        labels = exclusions(t)
        # Keep verified exclusions even if a second, unsupported label
        # requires a full ordering pause.
        if labels:
            x["allergies"] = sorted(set(x.get("allergies", [])) | labels)
        if (
            x.get("unverified_restriction")
            or labels is None
            or not allergies <= set(ALLERGENS)
        ):
            s.constrain({**x, "unverified_restriction": True})
            return reply(
                "I can’t verify that restriction from the menu. Ordering is paused. Check ingredients with the restaurant before resetting chat limits.",
                action="refuse",
            )
        allergies.update(labels)
        if allergies:
            x["allergies"] = sorted(allergies)
        minutes = re.search(r"(\d+)\s*min", t)
        ceiling = price_limit(t)
        if ceiling is None:
            ceiling = intent.budget
        if ceiling is not None:
            x["budget"] = max(
                0,
                ceiling
                if dialog.PRICE_CHANGE.search(t) and price_limit(t) is not None
                else min(ceiling, x.get("budget", ceiling)),
            )
        eta = int(minutes[1]) if minutes else intent.minutes
        if eta is not None:
            x["minutes"] = min(eta, x.get("minutes", eta))
        s.constrain(x)
        rid = re.search(r"\br\d{3}\b", t)
        restaurant = rid[0].upper() if rid else ""
        named = VENUE.search(t)
        if not named and re.search(r"\bfrom\s+[a-z ]+ \d{1,3}\b", t):
            return reply(
                "I couldn’t find that restaurant here. Which other restaurant should I try?",
                action="clarify",
            )
        if named:
            candidates = (await tool("search_restaurants", query=named[0]))["items"]
            exact = [r for r in candidates if r["name"].lower() == named[0]]
            if len(exact) != 1:
                return reply(
                    "I couldn’t find that restaurant here. Which other restaurant should I try?",
                    action="clarify",
                )
            restaurant = exact[0]["id"]
            t = t[: named.start()] + " " + t[named.end() :]
        cuisine = next(
            (
                c
                for c in CUISINES
                if c.lower() in t or c == "Desserts" and "dessert" in t
            ),
            "" if restaurant else intent.cuisine,
        )
        if req.kind == "venues":
            state["objective"]["tool"] = "search_restaurants"
            venues = (await tool("search_restaurants", cuisine=cuisine))["items"][:5]
            return reply(
                "\n".join(
                    f"{v['name']} ({v['id']}) · {v['cuisine']} · {v['rating']}/5"
                    for v in venues
                )
                or "No matching open restaurants.",
                action="restaurants",
            )
        dish = next(
            (
                name
                for name in DISHES
                if re.search(r"\b" + re.escape(name) + r"s?\b", t)
                and name not in labels
            ),
            "",
        )
        key = re.search(r"\bd\d{4}\b", t)
        if key:
            dish = key[0]
        elif (
            not dish
            and not restaurant
            and not cuisine
            and intent.dish.lower() not in labels
        ):
            dish = intent.dish
        if (
            dish
            and intent.cuisine == cuisine
            and cuisine.lower() not in t
            and "dessert" not in t
        ):
            cuisine = ""
        if dish and cuisine == "Biryani" and "biryani" in dish:
            cuisine = ""
        spicy = bool(re.search(r"spicy|teekha|tikha", t)) or intent.spicy
        qty = re.search(
            r"(?:^|order |for |get me |add |want )(\d+|" + "|".join(NUMS) + r")\b", t
        )
        count = number(qty[1]) if qty else intent.quantity or 1
        sort_by = "recommended"
        if re.search(
            r"\b(cheap(?:er|est)?|lowest price|least expensive|affordable)\b", t
        ):
            sort_by = "price"
        elif re.search(r"\b(fastest|quickest|soonest)\b", t):
            sort_by = "eta"
        group = MEAL_COUNT.search(t) or PEOPLE.search(t) or resize
        guests = number(group[1]) if group else intent.guests
        companions = re.search(
            r"\b(?:me|myself) (?:and|plus|with) (?:my )?"
            + COUNT
            + r" (?:friends|roommates|guests|colleagues|classmates|siblings)\b",
            t,
        )
        if companions:
            guests = 1 + number(companions[1])
        refine = prior_meal and (
            resize
            or sort_by != "recommended"
            or (
                not (dish or restaurant or cuisine)
                and (
                    ceiling is not None
                    or eta is not None
                    or labels
                    or spicy
                    or re.search(r"\b(veg|vegetarian|jain)\b", t)
                )
            )
        )
        if prior_meal and cuisine and not dish and not restaurant:
            refine = True
        if guests == 1:
            if prior_meal and not (dish or cuisine or restaurant):
                dish = prior_meal.get("query", "")
                cuisine = prior_meal.get("cuisine", "")
                restaurant = prior_meal.get("restaurant_id", "")
                spicy = spicy or prior_meal.get("spicy", False)
            prior_meal = None
            refine = False
            guests = None
            count = 1
        if guests is None and refine:
            guests = prior_meal.get("guests")
        ask_group = re.fullmatch(
            r"(?:plan (?:a )?)?(?:group meal|meal for (?:my |a )?group|family dinner|plan a meal)(?: .*?)?",
            t,
        )
        if guests is not None or ask_group or (refine and not prior_meal.get("guests")):
            if s.cart:
                return reply(
                    "Your cart has items. Finish or clear it before planning a group meal. I kept your cart.",
                    action="blocked",
                )
            base = prior_meal if refine else {}
            request = {
                "query": dish or base.get("query", ""),
                "cuisine": cuisine or base.get("cuisine", ""),
                "restaurant_id": restaurant or base.get("restaurant_id", ""),
                "spicy": spicy or base.get("spicy", False),
                "sort_by": sort_by
                if sort_by != "recommended"
                else base.get("sort_by", "recommended"),
            }
            if guests is None or not 2 <= guests <= 10:
                return {
                    **reply(
                        "How many people? I can plan one portion each for 2 to 10 people.",
                        action="clarify",
                    ),
                    "search": {"meal": request},
                }
            state["objective"]["tool"] = "plan_meal"
            result = await tool("plan_meal", request={**request, "guests": guests})
            plans = result["plans"]
            if plans:
                msg = f"One portion each for {guests}. " + (
                    "Compare the plans or change the group size."
                    if len(plans) > 1
                    else "One plan fits your limits."
                )
            else:
                msg = f"No meal for {guests} fits all your limits in {s.p['city']}. I kept your restrictions. Try a smaller group or another cuisine."
            return {
                **reply(msg, action="plan" if plans else "alternative"),
                "plans": plans,
                "search": {"meal": result["request"]},
            }
        if (
            sort_by != "recommended"
            and not previous
            and not (dish or cuisine or restaurant or x or "food" in t)
        ):
            return clarify()
        # A filter-only refinement keeps the last dish, venue and serving count.
        if (
            previous
            and not (dish or cuisine or restaurant)
            and (
                req.kind == "alternatives"
                or t == "milder"
                or ceiling is not None
                or eta is not None
                or labels
                or sort_by != "recommended"
                or spicy
                or re.search(r"\b(?:only|instead|jain|veg|vegetarian)\b", t)
            )
        ):
            dish = previous.get("query", "")
            cuisine = previous.get("cuisine", "")
            restaurant = previous.get("restaurant_id", "")
            spicy = spicy or previous.get("spicy", False)
            if sort_by == "recommended":
                sort_by = previous.get("sort_by", "recommended")
            if not qty and not intent.quantity:
                count = previous.get("quantity", 1)
        if not 1 <= count <= 99:
            return reply("Choose a quantity between 1 and 99.", action="blocked")
        if not any(
            [
                (req.kind == "alternatives" or t == "milder") and previous,
                dish,
                cuisine,
                restaurant,
                spicy,
                ceiling is not None
                or eta is not None
                or labels
                or intent.diet != "any",
                re.search(
                    r"\b(?:veg|vegetarian|nonveg|jain|eggetarian|food|non-veg|breakfast)\b",
                    t,
                ),
                "lunch" in t,
                "dinner" in t,
                sort_by != "recommended",
            ]
        ):
            return clarify()
        search = {
            "query": dish,
            "cuisine": cuisine,
            "restaurant_id": restaurant,
            "spicy": spicy,
            "quantity": count,
            "sort_by": sort_by,
        }
        if t == "milder" and previous and s.convo["picks"]:
            ids = s.convo["picks"]
            source = s.dishes(
                ids=[mem["focus"] if mem.get("focus") in ids else ids[0]]
            )[0]
            search.update(max_spice=source["spice_level"] - 1, spicy=False)
        if "cheaper" in t and previous and s.convo["picks"]:
            prior = next(
                m["picks"] for m in reversed(s.convo["messages"]) if m.get("picks")
            )
            anchor = next((d for d in prior if d["id"] == mem.get("focus")), prior[0])
            search["max_price"] = anchor["price"] - 1
        skip = set()
        if req.kind == "alternatives":
            ids = s.convo["picks"]
            if not ids:
                return clarify()
            reference = s.dishes(
                ids=[mem.get("focus") if mem.get("focus") in ids else ids[0]]
            )
            if not reference:
                return clarify()
            if "same restaurant" in t:
                search.update(
                    restaurant_id=reference[0]["restaurant_id"], query="", cuisine=""
                )
                dish = ""
            if "less spicy" in t or "milder" in t:
                search.update(spicy=False, max_spice=reference[0]["spice_level"] - 1)
            if "within my budget" not in t:
                skip = set(ids)
        state["objective"]["tool"] = "search_dishes"
        items = [
            d
            for d in (await tool("search_dishes", **search))["items"]
            if d["id"] not in skip
        ][:3]
        if dish:
            items = [
                item
                for item in items
                if all(
                    word in (item["name"] + " " + item["id"]).lower()
                    for word in dish.lower().split()
                )
            ]
        if not items:
            allergies = set(s.limits()["allergies"])
            conflict = next(
                (
                    a
                    for a, pattern in (
                        ("shellfish", r"prawn|crab"),
                        ("soy", r"chinese"),
                        ("egg", r"egg fried rice|egg biryani"),
                    )
                    if a in allergies and re.search(pattern, t)
                ),
                None,
            )
            reason = (
                ("Those items list " + conflict + ", which you’ve excluded. ")
                if conflict
                else ("No eligible match in " + s.p["city"] + ". ")
            )
            limits = s.limits()
            if limits["budget"] is not None:
                reason += (
                    f"Your total limit is ₹{limits['budget']} for {count} portion(s). "
                )
            if limits["minutes"] is not None:
                reason += f"Delivery must fit {limits['minutes']} min. "
            return reply(
                reason
                + "I kept your restrictions. Would you like another dish or cuisine?",
                action="alternative",
            )
        groups = {}
        for item in items:
            groups.setdefault(item["restaurant_id"], []).append(item)
        items = [i for group in groups.values() for i in group]
        best = items[0]
        message = f"{best['restaurant']} · {best['name']} leads with {dialog.advice(best, s.limits(), count)}. Prices are per portion."
        if sort_by == "price":
            message += " Lowest price first."
        elif sort_by == "eta":
            message += " Fastest arrival first."
        if count > 1:
            message += f" Selecting one adds {count} portions."
        return {
            **reply(
                message + ' Choose one or say "add the first one".', items, "recommend"
            ),
            "search": search,
        }
    except (Rule, ToolError) as error:
        message = str(error).split(": ", 1)[-1]
        if (
            re.search(
                r"validation error|traceback|input_value|sqlalchemy|exception|https?://|pydantic",
                message,
                re.IGNORECASE,
            )
            or len(message) > 350
        ):
            message = (
                "I couldn’t validate that request. Please check the item and quantity."
            )
        if "exceeds your" in message and state["calls"]:
            q = state["calls"][-1]["parameters"].get("quantity")
            if q is not None:
                message = f"With quantity {q}, the cart total of " + message
        return reply(message, action="blocked")


def remember(state):
    if state.get("replay"):
        return {}
    s = state["shop"]
    memory, activity, keys = dialog.snapshot(state)
    messages = s.convo["messages"] + [
        {"user": True, "text": state["message"]},
        {
            "text": state["answer"],
            "activity": activity,
            "request_id": state.get("request_id"),
            "memory": memory,
            "picks": state["picks"],
            "plans": state["plans"],
            "trace": state["trace"],
            "mode": state["mode"],
            "search": state.get("search", {}),
        },
    ]
    s.sql(
        """update conversations set messages=cast(:m as jsonb),picks=cast(:p as jsonb) where owner=:uid""",
        m=json.dumps(messages[-40:]),
        p=json.dumps(keys),
    )
    return {"activity": activity, "memory": memory}


graph = StateGraph(Turn)
graph.add_node("understand", understand)
graph.add_node("decide", decide)
graph.add_node("verify", verify)
graph.add_node("remember", remember)
graph.add_edge(START, "understand")
graph.add_edge("understand", "decide")
graph.add_edge("decide", "verify")
graph.add_edge("verify", "remember")
graph.add_edge("remember", END)
assistant = graph.compile()


def chat(open_shop, message, plan_id=None, request_id=None, context=None):
    state = asyncio.run(
        assistant.ainvoke(
            {
                "open_shop": open_shop,
                "context": context or {},
                "message": message,
                "plan_id": plan_id,
                "request_id": request_id,
                "start": time.perf_counter(),
            }
        )
    )
    return {
        k: state[k]
        for k in (
            "answer",
            "action",
            "mode",
            "picks",
            "plans",
            "trace",
            "activity",
            "memory",
        )
    }
