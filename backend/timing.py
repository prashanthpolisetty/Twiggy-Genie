"""Deterministic meal-time ranking, applied only to eligible catalogue rows."""
from datetime import datetime, timedelta, timezone
from typing import Literal

IST = timezone(timedelta(hours=5, minutes=30))
MealTime = Literal["breakfast", "lunch", "snack", "dinner", "late night"]
PREFER = {
    "breakfast": ("idli", "dosa", "poha", "upma", "paratha", "uttapam", "oats"),
    "lunch": ("thali", "rice", "rajma", "biryani", "bowl", "dal"),
    "snack": ("chaat", "samosa", "pav", "roll", "momo", "sandwich", "tikki", "puri"),
    "dinner": ("paneer", "biryani", "roti", "curry", "dal", "naan", "thali"),
    "late night": ("soup", "salad", "khichdi", "idli", "wrap"),
}


def current_period(hour=None) -> MealTime:
    hour = datetime.now(IST).hour if hour is None else hour
    if 5 <= hour < 11:
        return "breakfast"
    if 11 <= hour < 16:
        return "lunch"
    if 16 <= hour < 19:
        return "snack"
    if 19 <= hour < 23:
        return "dinner"
    return "late night"


def matches(item, period):
    return any(word in item["name"].lower() for word in PREFER[period])


def rank_for_period(items, period):
    # Preserve the original recommendation order within each category.
    return sorted(items, key=lambda d: not matches(d, period))
