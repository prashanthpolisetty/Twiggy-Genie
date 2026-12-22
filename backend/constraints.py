"""Offline extraction for the published menu labels. Never infer an allergen guarantee."""

import json
import re

from .db import ROOT

# Use only original names for entity recognition. Availability and eligibility
# are rechecked against PostgreSQL, and descriptions never enter the agent.
VENUE = re.compile(
    r"\b(?:"
    + "|".join(
        re.escape(row["name"].lower())
        for row in json.loads(
            (ROOT / "data/restaurants.json").read_text(encoding="utf8")
        )
    )
    + r")\b"
)

DISHES = sorted(
    {
        i["name"].split(" (")[0].lower()
        for i in json.loads((ROOT / "data/dishes.json").read_text(encoding="utf8"))
    }
    | {
        "chicken biryani",
        "fried rice",
        "dosa",
        "prawn",
        "chicken",
        "paneer",
        "kathi",
        "vada",
        "idli",
        "biryani",
        "thali",
        "salad",
        "rice",
        "brownie",
        "upma",
        "chaat",
        "dal",
        "noodles",
        "fish",
        "jamun",
        "khichdi",
        "paratha",
        "bhel",
        "tikka",
        "roll",
        "sambar",
        "egg",
        "custard",
        "mutton",
        "crab",
        "puri",
        "chole",
        "manchurian",
    },
    key=lambda n: (-len(n), n),
)

ALIASES = {
    "dairy": r"dairy|milk|lactose",
    "tree_nut": r"tree[ _-]?nuts?|almonds?|cashews?|pistachios?|walnuts?|hazelnuts?",
    "peanut": r"peanuts?|groundnuts?",
    "soy": r"soy(?:a|beans?)?",
    "gluten": "gluten",
    "egg": "eggs?",
    "shellfish": r"shellfish|prawns?|shrimp|crabs?",
    "nuts": r"nuts?",
}
PREFIX = r"\b(?:no|avoid|without|allergic to|allerg(?:y|ies) to|exclude|free of|(?:can't|cannot|can’t|mustn't) (?:eat|have|consume))\s+"
LABEL = re.compile(r"\b(?:" + "|".join(ALIASES.values()) + r")\b")


def exclusions(text):
    text = re.sub(r"\btree[ _-]?nuts?\b", "tree_nut", text)
    excluded = set()
    for label, term in ALIASES.items():
        word = r"\b(?:" + term + r")\b"
        if re.search(
            PREFIX
            + r"[^.!?]{0,54}?"
            + word
            + r"|"
            + word
            + r"[ -](?:free\b|allerg|intoleran)",
            text,
        ):
            excluded.add(label)
    if "nuts" in excluded:
        excluded.remove("nuts")
        excluded.update(["peanut", "tree_nut"])
    # Avoid assuming the seven menu tags cover other ingredients.
    remaining = LABEL.sub("listed", text)
    if re.search(r"\b(vegan|sesame|mustard)\b", text):
        return None
    if re.search(r"\b(?:allerg\w*|intoleran\w*)\b", text) and not excluded:
        return None
    if re.search(
        r"\b(?!listed\b|an?\b|have\b|am\b|i\b|food\b)\w+[ -](?:allerg(?:y|ies)|intolerance|free)\b"
        r"|\ballerg(?:ic|y|ies) to (?!listed\b)"
        r"|\blisted\s+(?:and|or)\s+(?!listed\b|i\b|please\b|find\b|show\b|get\b|suggest\b|order\b|under\b|within\b|no\b)\w+",
        remaining,
    ):
        return None
    return excluded


def price_limit(text):
    money = re.search(
        r"(?:(\bunder|\bbelow|less than|\bwithin|\bbudget(?: of)?|upto|up to|at most|max(?:imum)?|no more than)\s*"
        r"(?:(?:₹|rs\.?|inr|rupees?)\s*)?|(?:₹|rs\.?\b|inr)\s*\.?\s*)(\d+)(?!\d|\s*min)",
        text,
    )
    if money:
        return int(money[2]) - int(money[1] in {"under", "below", "less than"})
    return None
