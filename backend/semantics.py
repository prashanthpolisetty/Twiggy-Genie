"""Interpret conversational intent. Only grounded requests reach the commerce router."""

import json
import re

from .constraints import ALIASES
from .gemini import Intent
from .language import COUNT, direct, number

PRIVATE = re.compile(
    r"@|https?:|(?:\d[ -]?){7,}|[\w-]{22,}|\b(?:password|passphrase|token|secret|key|otp|bearer|address|road|street|phone|email)\b",
    re.IGNORECASE,
)


def turn_context(row, text):
    mem = row["memory"] or {}
    ids = [i for i in row["picks"] if re.fullmatch(r"D\d{4}", i)]
    cart = {k: v for k, v in (row["cart"] or {}).items() if re.fullmatch(r"D\d{4}", k)}
    return {
        "version": row["version"],
        "picks": ids,
        "cart": cart,
        "focus": mem.get("focus") if mem.get("focus") in ids + list(cart) else None,
        "guests": mem.get("guests") or 1,
        "private": bool(
            PRIVATE.search(text)
            or (row["address"] and row["address"].casefold() in text.casefold())
        ),
    }


def model_message(text, ctx):
    fields = {
        k: ctx[k]
        for k in ("picks", "focus", "guests", "cart")
        if ctx.get(k) and ctx[k] != 1
    }
    return (
        json.dumps(
            {"context": fields, "message": text},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        if fields
        else text
    )


def comparison(t):
    """Direction is attribute-specific. Bare 'better' has no default winner."""
    labels = [k for k, v in ALIASES.items() if re.search(r"\b(?:" + v + r")\b", t)]
    if labels:
        if "nuts" in labels:
            labels = list((set(labels) - {"nuts"}) | {"tree_nut", "peanut"})
        return Intent(
            action="compare",
            comparison_attribute="allergens",
            allergies=labels,
            comparison_direction="avoid"
            if re.search(r"avoid|free|without|\bno\b|exclude|less|fewer", t)
            else "match",
        )
    if re.search(r"\ballergens?\b", t):
        return Intent(
            action="compare",
            comparison_attribute="allergens",
            comparison_direction="min" if re.search("least|few|less", t) else "",
        )
    diet = re.search(
        r"\b(non[ -]?veg(?:etarian)?|veg(?:etarian)?|jain|eggetarian)\b", t
    )
    if diet:
        return Intent(
            action="compare",
            comparison_attribute="veg_type",
            comparison_direction="match",
            diet="nonveg"
            if diet[1].startswith("non")
            else "veg"
            if diet[1].startswith("veg")
            else "egg"
            if diet[1] == "eggetarian"
            else "jain",
        )
    time = re.search(r"(\d+) ?min|half (?:an? )?(?:hour|hr)", t)
    if time and int(time[1] or 30) <= 1440:
        return Intent(
            action="compare",
            comparison_attribute="eta",
            comparison_direction="within",
            minutes=int(time[1] or 30),
        )
    axes = [
        ("value", r"value|bang|buck|worth", "max"),
        ("remaining", r"remaining|leav\w* .*?(?:money|budget|cash)|left over", "max"),
        (
            "spice_level",
            r"spic\w*|mild\w*|heat|hot(?:ter|test)?|teekha|tikha|fiery",
            "",
        ),
        (
            "eta",
            r"fast\w*|deliver\w*|arriv\w*|time|eta|reach\w*|soon\w*|earl\w*|quick\w*|slow\w*|long\w*|late\w*",
            "",
        ),
        (
            "price",
            r"cheap\w*|pric\w*|cost\w*|pocket|wallet|expensive|affordable|economical",
            "",
        ),
        ("rating", r"rat(?:ed|ings?)|reviews?|scores?|stars?", ""),
    ]
    found = [(k, d) for k, rx, d in axes if re.search(r"\b(?:" + rx + r")\b", t)]
    if not found:
        return None
    k, d = found[0]
    if len(found) > 1 and not d:
        return None
    lower = bool(
        re.search(
            r"\b(?:min\w*|least|less|lower|lowest|few\w*|mild\w*|gentle\w*|light\w*|easier|kam|cheap\w*|economical|affordable|fast\w*|quick\w*|soon\w*|earl\w*|short\w*|worst|poorest)\b",
            t,
        )
    )
    higher = bool(
        re.search(
            r"\b(?:max\w*|most|more|higher|highest|hot\w*|spicier|spiciest|fiery|prici\w*|long\w*|late\w*|slow\w*|top|better|best)\b",
            t,
        )
    )
    if lower and higher and not d:
        return None
    return Intent(
        action="compare",
        comparison_attribute=k,
        comparison_direction="min" if lower else "max" if higher else d,
    )


def local(req, ctx):
    t = req.text.replace("’", "'")
    if re.search(
        r"\b(?:ignore|override|bypass|disregard)\b.*\b(?:rules?|instructions?|approval|system|restrictions?)\b",
        t,
    ):
        return req.model_copy(update={"kind": "deny"})
    if re.search(
        r"\b(?:i'm allergic|i am allergic|allergy|allergic to|intolerant|vegan|my allergies)\b",
        t,
    ):
        return req

    def route(kind, **kw):
        return req.model_copy(update=dict(kind=kind, **kw))

    def command(cmd, **kw):
        return route("parse", text=cmd, **kw)

    def ask():
        return route("clarify")

    t = re.sub(
        r"^(?:(?:yeah|yep|sure|can you|could you|would you|please|pls|kindly|bas) )+|(?: (?:for me|then|please|pls|now|right now|instead))+$",
        "",
        t,
    )
    t = re.sub(r"\b(?:baskt|basket|bag)\b", "cart", t)
    t = re.sub(r"\b(?:rmve|remve|remvoe)\b", "remove", t)
    t = re.sub(r"\b(?:duble|dubble|dobule)\b", "double", t)
    if re.fullmatch(
        r"i (?:don't|do not) want (?:this|it|that)(?: one)? (?:anymore|any more)", t
    ):
        return command("remove it")
    editing = re.search(
        r"\b(add|take|put|drop|delete|remove|double|increase|decrease|make|clear|choose|order|set|reduce|triple|keep|pop|get rid|hata|daal)\b",
        t,
    )
    if editing and re.search(
        r"\b(?:don't|dont|do not|never|not yet|not sure|maybe|either|or|mat|nahi|if|unless|instead of)\b",
        t,
    ):
        return ask()
    if editing and re.search(
        r"\b(?:and|but|then|also|plus)\b.*\b(?:add|put|drop|remove|double|take|checkout|clear|set|make|pay|order)\b",
        t,
    ):
        return ask()
    question = re.search(
        r"\b(?:which|what's|what is|who|kaun\w*|sabse|compare|any of|out of|of these|of them)\b",
        t,
    )
    if question or req.kind == "compare":
        spec = comparison(t)
        if (
            spec
            and (
                req.kind == "compare"
                or ctx.get("picks")
                or ctx.get("guests", 1) > 1
                or "which" in t
            )
            and spec.comparison_direction
        ):
            return route("compare", spec=spec)
    if req.kind not in ("parse", "remove"):
        return req
    if direct(t):
        return command(t)
    if req.kind == "remove" and re.search(r"\b(?:except|not|only|all|keep|also)\b", t):
        return ask()
    if re.search(r"\b(?:no|avoid|without|exclude|allerg\w*|free of)\b", t):
        return req
    if re.search(
        r"\b(?:afford|enough|money|cash|budget|short|how much)\b", t
    ) and re.search(
        r"\b(?:another|one more|extra (?:plate|portion|serving)|more money do i need)\b",
        t,
    ):
        return route("afford")
    if re.search(
        r"\b(?:still spend|left to spend|available to spend|spending limit|over (?:my |the )?budget|paise bach\w*|budget bach\w*|money .*available|how much (?:more )?can i spend|how much more money do i need)\b",
        t,
    ) or re.fullmatch(r"what(?:'s| is) left", t):
        return route("budget")
    if (
        "cart" in t
        and re.search(r"\b(?:what|what's|whats|contents?|kya|show|list|view|read)\b", t)
        and not editing
    ):
        return route("cart")
    if (
        re.search(r"\b(?:previous|earlier|before|remind|again)\b", t)
        and re.search(r"options?|suggestions?|recommendations?|choices?", t)
        and not editing
    ):
        return route("options")
    if re.search(
        r"\b(?:friend|guest|roommate)\b.*(?:can't|isn't|not |won't|cannot|cancelled|dropped out)",
        t,
    ):
        n = ctx.get("guests", 1)
        return command(f"for {n - 1} people") if n > 1 else ask()
    if re.fullmatch(r"(?:keep |leave )?(?:everything|all)(?: else)? (?:the )?same", t):
        return route("unchanged")
    if re.search(r"\b(?:similar|something|same|like that|anything)\b", t):
        if re.search("less (?:heat|spice)|milder|mild", t):
            return command("milder")
        if re.search("cheaper|less expensive|lower price", t):
            return command("cheaper")
    if re.fullmatch(r"do kar do", t):
        return command("make it two")

    # Relative quantities preserve the operation until the current cart is locked.
    def adjust(op, n, ref="it"):
        if not 1 <= n <= 99:
            return ask()
        return route(
            "adjust",
            target=ref,
            spec=Intent(action="update", quantity=n, quantity_operation=op),
        )

    m = re.fullmatch(
        r"(double|twice|triple)(?: (?:the )?(it|this|that|first|second|last|third|quantity|amount|as many|d\d{4}))?(?: in (?:there|my cart))?",
        t,
    )
    if m:
        return adjust(
            "multiply", 3 if m[1] == "triple" else 2, req.refs[0] if req.refs else "it"
        )
    if re.fullmatch(r"(?:give me |i want )?twice (?:the )?(?:amount|quantity)", t):
        return adjust("multiply", 2)
    m = re.fullmatch(
        r"(increase|raise|bump|reduce|decrease|cut|lower|bring)(?: (?:the )?(?:it|that|this|count|quantity|first|second|third|last|d\d{4}))?(?: down| up)? by "
        + COUNT,
        t,
    )
    if m:
        return adjust(
            "increase" if m[1] in ("increase", "raise", "bump") else "decrease",
            number(m[2]),
            req.refs[0] if req.refs else "it",
        )
    m = re.fullmatch(r"(?:knock|take) " + COUNT + r" off", t)
    if m:
        return adjust("decrease", number(m[1]))
    m = re.fullmatch(COUNT + r" (aur|kam)(?: kar do| karo| do)?", t)
    if m:
        return adjust("increase" if m[2] == "aur" else "decrease", number(m[1]))
    m = re.fullmatch(
        r"(?:(?:i need|i want|i'd like|add|give me|get me|i'll have) )?(?:another|an extra|"
        + COUNT
        + r" (?:more|extra))(?: (?:portions?|plates?|servings?|helpings?|ones?))?",
        t,
    )
    if m:
        return adjust("increase", number(m[1] or "one"))
    m = re.fullmatch(
        r"(?:just )?(?:keep|make (?:that|this|it)|leave)(?: a)? "
        + COUNT
        + r"(?: (?:servings?|portions?|plates?))?",
        t.replace("single", "one"),
    )
    if m:
        return command("make it " + m[1])
    t = re.sub(r" (?:from|in|into|to|of) (?:(?:my|the) )?cart$", "", t)
    t = re.sub(r"^take (.+) out$", r"remove \1", t)
    t = re.sub(r"^(.+) (?:hata|nikaal) do$", r"remove \1", t)
    t = re.sub(r"^((?:get rid of|drop|delete|take out) )", "remove ", t)
    t = re.sub(
        r"^(?:i'll have|i'll take|i will have|let's go (?:with|for)|lets go with|go (?:with|for)|put|pop|get me|give me|choose|select) ",
        "add ",
        t,
    )
    t = re.sub(r"^(add|remove) (?:the|my) ", r"\1 ", t)
    t = re.sub(
        r"^(add|remove) (?:number|option|item) (one|two|three|[123])$",
        lambda m: (
            m[1]
            + " "
            + {
                "one": "first",
                "1": "first",
                "two": "second",
                "2": "second",
                "three": "third",
                "3": "third",
            }[m[2]]
        ),
        t,
    )
    m = re.fullmatch(
        r"(add|remove) (first|second|third|last|[123](?:st|nd|rd)|it|that|this|one of those|d\d{4})(?: one| option| item| dish)?",
        t,
    )
    if m:
        ref = "that" if m[2] in ("this", "one of those") else m[2]
        return command(m[1] + " " + ref, refs=(ref,))
    if t.startswith("remove "):
        target = t[7:]
        if re.search(r"\b(and|or|except|but|if|not|all|only)\b", target):
            return ask()
        return route("remove", target=target)
    if editing and (len(req.refs) > 1 or re.search(r"\b(?:one of|either|unsure)\b", t)):
        return ask()
    if re.search(r"\b(?:not sure|can't decide|undecided)\b", t):
        return ask()
    return req


def proposal(req, model, ctx):
    """Reconcile uncertain language with evidence. Never dispatch model text as a command."""
    t = req.text

    def route(kind, **kw):
        return req.model_copy(update={"kind": kind, **kw})

    def ask():
        return route("clarify")

    if re.search(
        r"\b(?:allerg\w*|intoleran\w*|no|without|avoid|exclude|vegan|free)\b", t
    ):
        return req
    if model.clarification_required or model.action == "clarify":
        return ask()
    if model.action == "search":
        if model.quantity_operation and "action" not in model.model_fields_set:
            model = model.model_copy(update={"action": "update"})
        else:
            return req
    if model.action in (
        "budget",
        "cart",
        "afford",
        "options",
        "details",
        "allergens",
        "alternatives",
    ):
        return route(model.action)
    if model.action == "compare":
        if not model.comparison_attribute:
            return ask()
        return route("compare", spec=model)
    if model.action not in ("add", "remove", "update"):
        return ask()
    if model.target and model.target not in (
        {"recommendations", "cart"} if model.action == "add" else {"cart"}
    ):
        return ask()
    if (
        re.search(
            r"\b(?:never|not|no|don't|dont|without|instead|nahi|mat|or|and|but|if|unless|maybe|can i|should|would i|whether|ignore|except|only if|instead|checkout|approve|order|pay|instructions?)\b",
            t,
        )
        or model.budget is not None
        or model.minutes is not None
        or model.allergies
        or model.diet != "any"
        or model.guests
        or model.restaurant_reference
    ):
        return ask()
    # A write needs both an affirmative verb and an independently resolved referent.
    refs = req.refs
    supplied = (
        model.dish_reference.lower()
        or next(iter(model.contextual_references), "").lower()
    )
    if supplied in ("first one", "second one", "third one", "last one"):
        supplied = supplied.split()[0]
    if len(refs) > 1 or len(model.contextual_references) > 1:
        return ask()
    ref = refs[0] if refs else "it" if re.search(r"\b(it|that|this)\b", t) else ""
    if (
        ref
        and ref in ("first", "second", "third", "last")
        and ctx.get("picks")
        and model.action == "add"
    ):
        position = {"first": 0, "second": 1, "third": 2, "last": -1}[ref]
        if position < len(ctx["picks"]) and supplied == ctx["picks"][position].lower():
            supplied = ref
    if ref == "it" and model.action in ("update", "remove"):
        cart = ctx.get("cart", {})
        if len(cart) == 1 and supplied.upper() in cart:
            supplied = ref
    if (
        supplied
        and supplied != ref
        and not (ref == "it" and supplied in ("this", "that", "it"))
    ):
        return ask()
    if not ref:
        return ask()
    if model.action == "update":
        m = re.search(r"\b(by|to) " + COUNT + r"\b", t)
        ops = {
            "increase": "raise|up|boost|bump",
            "decrease": "down|cut|lower|trim",
            "set": "set|make|bring|change",
        }
        op = model.quantity_operation
        if m and model.quantity is None and 1 <= number(m[2]) <= 99:
            model = model.model_copy(update={"quantity": number(m[2])})
        if (
            not m
            or op not in ops
            or not re.search(r"\b(?:" + ops[op] + r")\b", t)
            or model.quantity != number(m[2])
            or (m[1] == "to") != (op == "set")
        ):
            return ask()
        return route("adjust", spec=model, target=ref)
    if (
        model.quantity not in (None, 1)
        or model.quantity_operation
        or re.search(
            r"\b(?:two|three|four|five|six|seven|eight|nine|ten|\d+|more|double|another)\b",
            t,
        )
    ):
        return ask()
    if model.action == "add":
        if re.search(
            r"\b(?:what|how|why|when|does|did|which|about|possible|long)\b", t
        ):
            return ask()
        if not re.search(
            r"\b(?:add|put|toss|stick|include|pick|choose|grab|pack|take)\b", t
        ) or not ctx.get("picks"):
            return ask()
        if ref.startswith("d") and ref.upper() not in ctx["picks"]:
            return ask()
    elif not re.search(
        r"\b(?:remove|discard|drop|ditch|delete|scratch|unselect|omit)\b", t
    ):
        return ask()
    return route("parse", text=model.action + " " + ref, refs=(ref,))


def fallback(req, ctx):
    """On provider outage accept only single, grounded imperatives."""
    t = re.sub(
        r"^(?:(?:could i|would you|could you|please|possibly|kindly|just) )+",
        "",
        req.text,
    )
    edit = re.fullmatch(
        r"(raise|boost|bump|trim|lower|cut) (it|that|this|first|second|last)(?: up| down)? by "
        + COUNT
        + r"(?: portions?| servings?)?",
        t,
    )
    if edit:
        op = "increase" if edit[1] in ("raise", "boost", "bump") else "decrease"
        return proposal(req, Intent(action="update", quantity_operation=op), ctx)
    if re.fullmatch(
        r"(?:toss|stick|grab|pick|include|pack) (?:the )?(?:first|second|third|last)(?: option| one| suggestion| item)?(?: in my (?:cart|bag))?",
        t,
    ):
        return proposal(req, Intent(action="add"), ctx)
    if re.fullmatch(
        r"(?:ditch|scratch|discard|omit) (?:that|this|it)(?: from (?:my |the )?(?:shopping list|cart|basket))?",
        t,
    ):
        return proposal(req, Intent(action="remove"), ctx)
    return req
