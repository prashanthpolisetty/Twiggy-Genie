"""Rank the actual options. Never infer missing labels or rank by an unrelated metric."""

from fractions import Fraction

from .commerce import ALLERGENS, eligible


def rank(items, spec, balance):
    if not spec:
        return None
    field = spec.comparison_attribute
    direction = spec.comparison_direction
    title = {
        "price": "price",
        "rating": "rating",
        "eta": "delivery",
        "spice_level": "spice",
        "value": "value",
        "remaining": "remaining budget",
        "allergens": "listed allergens",
    }
    winners = []
    if field == "veg_type" and spec.diet != "any":
        label = {
            "veg": "Vegetarian",
            "nonveg": "Non-vegetarian",
            "egg": "Eggetarian",
            "jain": "Jain-friendly",
        }[spec.diet]
        if any(
            d.get("veg_type") is None
            or (spec.diet == "jain" and "jain_friendly" not in d)
            for d in items
        ):
            return None
        winners = [
            d
            for d in items
            if eligible(d, "meat_only" if spec.diet == "nonveg" else spec.diet)
        ]
    elif field == "allergens" and direction in ("match", "avoid"):
        if (
            not spec.allergies
            or not set(spec.allergies) <= set(ALLERGENS)
            or any(d.get("allergens") is None for d in items)
        ):
            return None
        label = ("No listed " if direction == "avoid" else "Lists ") + ", ".join(
            spec.allergies
        )
        winners = [
            d
            for d in items
            if bool(set(d["allergens"]) & set(spec.allergies)) == (direction == "match")
        ]
    elif field == "eta" and direction == "within" and spec.minutes is not None:
        if any(d.get("eta") is None for d in items):
            return None
        label = f"Estimated delivery within {spec.minutes} min"
        winners = [d for d in items if d["eta"] <= spec.minutes]
    elif field in title and direction in ("max", "min"):

        def score(d):
            if field == "remaining":
                return (
                    balance - d["price"]
                    if balance is not None and d.get("price") is not None
                    else None
                )
            if field == "value":
                return (
                    Fraction(str(d["rating"])) / d["price"]
                    if d.get("price") and d.get("rating") is not None
                    else None
                )
            if field == "allergens":
                return len(d["allergens"]) if d.get("allergens") is not None else None
            return d.get(field)

        values = [score(d) for d in items]
        if None in values:
            return None
        low = direction == "min"
        best = (min if low else max)(values)
        winners = [d for d, v in zip(items, values) if v == best]
        label = ("Lowest " if low else "Highest ") + title[field]
        if field == "eta":
            label = ("Fastest" if low else "Slowest") + f" delivery ({best} min)"
        if field in ("rating", "spice_level"):
            label += f" ({best}/5)"
        if field in ("price", "remaining"):
            label += f" (₹{best})"
        if field == "value":
            label += f" ({float(best) * 100:.2f} rating points per ₹100)"
        if field == "allergens":
            label += f" ({best})"
    else:
        return None
    ids = [i["id"] for i in winners]
    heading = label + " · " + (" and ".join(ids) or "No matching option") + "."
    return {"attribute": field, "direction": direction, "ids": ids, "heading": heading}
