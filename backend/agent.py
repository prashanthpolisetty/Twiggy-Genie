"""LangGraph proposes filters. A bounded action router is the only tool caller."""

import asyncio
import json
import os
import re
from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from mcp.server.fastmcp.exceptions import ToolError

from .commerce import ALLERGENS, CUISINES, Rule, Shop
from .constraints import DISHES, VENUE, exclusions, price_limit
from .gemini import Gemini, Intent
from .language import (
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
    normalize,
    number,
)
from .tools import invoke

KEY = None if os.getenv("TWIGGY_OFFLINE") == "1" else os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
BACKUP = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.8-flash")
provider = Gemini()


class Turn(TypedDict, total=False):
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


async def understand(state):
    text = state["message"]
    intent = Intent()
    mode = "Offline parser"
    normalized = normalize(text)
    if (
        direct(normalized)
        or normalized in DISHES
        or re.fullmatch(
            r"(?:(?:spicy|veg|vegetarian|jain) )*(?:veg|jain|lunch|dinner|dosa|biryani|thali|rice|paneer)"
            r"(?: (?:under|within|below) ₹?\s*\d+)?(?: (?:in|within) \d+ min(?:utes)?)?"
            r"(?: (?:no|without) (?:peanuts?|gluten|soy|dairy|eggs?))?",
            normalized,
        )
    ):
        mode = "Local command"
    elif KEY and not re.search(
        r"@|https?://|(?:\d[ -]?){8,}|(?:password|api key|bearer|otp)\b",
        text,
        re.IGNORECASE,
    ):
        intent, mode = await provider.extract(KEY, MODEL, BACKUP, text)
    return {
        "mode": mode,
        "intent": intent,
        "trace": [],
        "picks": [],
        "plans": [],
        "shop": state["open_shop"](),
    }


async def decide(state):
    s = state["shop"]
    intent = state["intent"]
    t = normalize(state["message"])
    trace = []
    last = s.convo["messages"][-1] if s.convo["messages"] else {}
    prior_meal = last.get("search", {}).get("meal")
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

    async def tool(name, **kwargs):
        trace.append(name)
        return await invoke(s, name, **kwargs)

    def reply(text, picks=None, action="reply"):
        return {"answer": text, "picks": picks or [], "trace": trace, "action": action}

    def clarify():
        return reply(
            "Which dish would you like? Tell me a cuisine, budget or dish name.",
            action="clarify",
        )

    def cart_line(arg):
        keys = sorted(s.cart)
        if arg.upper() in s.cart:
            return arg.upper()
        if arg in ORDINAL and ORDINAL[arg] < len(keys):
            return keys[ORDINAL[arg]]
        if arg in ("it", "that") and len(keys) == 1:
            return keys[0]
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
        if state["mode"] == "Gemini · blocked":
            return reply(
                "I can help with food searches and your cart. Please rephrase your request.",
                action="refuse",
            )
        if re.fullmatch(
            r"(?:yes|confirm|checkout|check out|place order|order now|review order|pay)[.!]?",
            t,
        ):
            if not s.cart:
                return clarify()
            if not s.pending():
                await tool("request_confirmation")
            return reply(
                "Review your cart and delivery details. Only you can approve the order.",
                action="review",
            )
        selection = PICK_PLAN.fullmatch(t)
        if selection or (
            last.get("plans")
            and re.fullmatch(
                r"(?:add|choose|select) (?:the )?(?:first|second|third)(?: one| plan| option)?",
                t,
            )
        ):
            offered = last.get("plans", [])
            pos = (
                int(selection[1]) - 1
                if selection
                else ORDINAL[re.search(r"first|second|third", t)[0]]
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
            added = await tool(
                "add_meal_to_cart", request=prior_meal, plan_id=offered[pos]["id"]
            )
            return reply(
                f"Added {sum(added['cart'].values())} portions from {offered[pos]['restaurant']} for ₹{added['total']}. Review the cart when you’re ready.",
                action="meal_added",
            )
        if t in ("clear cart", "empty cart"):
            await tool("clear_cart")
            return reply("I emptied your cart.")
        if t in ("my orders", "order status", "track my order"):
            orders = (await tool("list_orders"))["orders"]
            return reply(
                "Latest order · " + orders[0]["status"]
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
                return ask_line()
            qty = number(edit[2])
            await tool("update_cart_item", dish_id=key, quantity=qty)
            return reply(f"Updated {key} to {qty}." if qty else "Item removed.")
        m = None if resize else EDIT.fullmatch(t)
        if m:
            verb, arg = m.groups()
            if verb == "remove":
                key = cart_line(arg)
                if not key:
                    return ask_line()
                await tool("remove_from_cart", dish_id=key)
                return reply("Item removed.")
            if verb in ("make it", "make that", "quantity"):
                qty = number(arg)
                if len(s.cart) != 1 or qty is None:
                    return ask_line()
                await tool("update_cart_item", dish_id=next(iter(s.cart)), quantity=qty)
                return reply(f"Quantity updated to {qty}." if qty else "Item removed.")
            if number(arg) is not None:
                return clarify()
            explicit = arg.startswith("d")
            if explicit:
                key = arg.upper()
            else:
                pos = ORDINAL.get(arg, 0)
                if pos >= len(s.convo["picks"]) or (
                    arg in ("it", "that") and len(s.convo["picks"]) != 1
                ):
                    return clarify()
                key = s.convo["picks"][pos]
            if previous.get("replace_id") and verb in ("choose", "select"):
                if key not in s.convo["picks"]:
                    return clarify()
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
            await tool("add_to_cart", dish_id=key, quantity=count)
            return reply(
                f"Added {count} to your cart. You can change the quantity or ask to check out."
            )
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
        if intent.diet in ("veg", "egg", "jain"):
            diets.add(intent.diet)
        if diets:
            x["diets"] = sorted(diets)
        allergies = set(x.get("allergies", [])) | set(intent.allergies)
        labels = exclusions(t)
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
            x["budget"] = max(0, min(ceiling, x.get("budget", ceiling)))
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
        if guests == 1 and not prior_meal:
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
                ceiling is not None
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
                dish,
                cuisine,
                restaurant,
                spicy,
                x,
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
        if "cheaper" in t and previous and s.convo["picks"]:
            prior = next(
                m["picks"] for m in reversed(s.convo["messages"]) if m.get("picks")
            )
            search["max_price"] = prior[0]["price"] - 1
        items = (await tool("search_dishes", **search))["items"][:3]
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
            return reply(
                reason
                + "I kept your restrictions. Would you like another dish or cuisine?",
                action="alternative",
            )
        groups = {}
        for item in items:
            groups.setdefault(item["restaurant_id"], []).append(item)
        items = [i for group in groups.values() for i in group]
        message = (
            f"I found {len(items)} options in {s.p['city']}. Prices are per portion."
        )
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
        return reply(str(error).split(": ", 1)[-1], action="blocked")


def remember(state):
    s = state["shop"]
    messages = s.convo["messages"] + [
        {"user": True, "text": state["message"]},
        {
            "text": state["answer"],
            "picks": state["picks"],
            "plans": state["plans"],
            "trace": state["trace"],
            "mode": state["mode"],
            "search": state.get("search", {}),
        },
    ]
    keys = [d["id"] for d in state["picks"]]
    if not keys and state["action"] in ("reply", "blocked"):
        keys = s.convo["picks"]
    s.sql(
        """update conversations set messages=cast(:m as jsonb),picks=cast(:p as jsonb) where owner=:uid""",
        m=json.dumps(messages[-40:]),
        p=json.dumps(keys),
    )
    return {}


graph = StateGraph(Turn)
graph.add_node("understand", understand)
graph.add_node("decide", decide)
graph.add_node("remember", remember)
graph.add_edge(START, "understand")
graph.add_edge("understand", "decide")
graph.add_edge("decide", "remember")
graph.add_edge("remember", END)
assistant = graph.compile()


def chat(open_shop, message, plan_id=None):
    state = asyncio.run(
        assistant.ainvoke(
            {"open_shop": open_shop, "message": message, "plan_id": plan_id}
        )
    )
    return {
        k: state[k] for k in ("answer", "action", "mode", "picks", "plans", "trace")
    }
