"""Single transaction boundary shared by browser, REST, agent and MCP."""

import hashlib
import json
import math
import re
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .db import one, query, rows

CITIES = {
    "Bengaluru": (12.972, 77.595),
    "Mumbai": (19.076, 72.878),
    "Delhi": (28.614, 77.209),
    "Chennai": (13.083, 80.271),
    "Hyderabad": (17.385, 78.487),
    "Pune": (18.520, 73.857),
}
ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]
CUISINES = [
    "Biryani",
    "Chinese",
    "Desserts",
    "Healthy",
    "North Indian",
    "Seafood",
    "South Indian",
    "Street Food",
]
Diet = Literal["veg", "jain", "egg", "any", "nonveg"]


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    city: str
    address: str = Field(min_length=1, max_length=160)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    diet: Diet = "any"
    allergens: list[str] = Field(default_factory=list, max_length=7)
    budget: int | None = Field(None, ge=1, le=1000000)


class Rule(ValueError):
    pass


def travel(r, p):
    a, b, c, d = map(math.radians, [p["lat"], p["lng"], r["lat"], r["lng"]])
    h = (
        math.sin((c - a) / 2) ** 2
        + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    )
    return math.ceil(2 * 6371 * math.asin(math.sqrt(min(1, h))) * 3)


def status(order):
    if order["cancelled"]:
        return "Cancelled"
    age = max(0, time.time() - order["created"])
    seconds = order["minutes"] * 60
    if age >= seconds:
        return "Delivered"
    if age >= max(120, seconds * 0.65):
        return "Out for delivery"
    if age >= 120:
        return "Preparing"
    return "Confirmed" if age >= 30 else "Placed"


def eligible(d, diet):
    if diet == "meat_only":
        return d["veg_type"] == "nonveg"
    if diet == "veg":
        return d["veg_type"] == "veg"
    if diet == "jain":
        return d["veg_type"] == "veg" and d["jain_friendly"]
    if diet == "egg":
        return d["veg_type"] in ("veg", "egg")
    return diet in ("nonveg", "any")


class Shop:
    def __init__(self, db, user):
        self.db, self.user, self.uid = db, user, user["id"]
        # Serialize all state changes for one owner, including concurrent REST and MCP requests.
        self.version = self.sql(
            "select version from carts where owner=:uid for update"
        ).scalar_one()
        self.p = one(
            db,
            """select p.diet,p.allergens,p.budget,p.extra,p.address_id,
             a.label address,a.city,a.lat,a.lng from profiles p left join addresses a on a.id=p.address_id
             and a.owner=p.owner where p.owner=:uid""",
            uid=self.uid,
        )
        self.cart = dict(
            self.sql("select dish_id,quantity from cart_items where owner=:uid").all()
        )
        self.convo = one(
            db,
            "select picks,messages from conversations where owner=:uid",
            uid=self.uid,
        )

    def sql(self, statement, **values):
        return query(self.db, statement, uid=self.uid, **values)

    def invalidate(self):
        self.version = self.sql(
            "update carts set version=version+1 where owner=:uid returning version"
        ).scalar_one()
        self.sql(
            "update confirmations set status='revoked' where owner=:uid and status='pending'"
        )

    def save(self, form):
        if form.city not in CITIES or not set(form.allergens) <= set(ALLERGENS):
            raise Rule("Choose a supported city and listed allergens.")
        centre = CITIES[form.city]
        if travel({"lat": centre[0], "lng": centre[1]}, form.model_dump()) > 150:
            raise Rule("Choose coordinates within 50 km of your selected city.")
        if self.cart and self.p["city"] != form.city:
            raise Rule("Empty your cart before changing cities.")
        previous = self.p["address_id"]
        address = self.sql(
            """insert into addresses(owner,label,city,lat,lng)
          values(:uid,:address,:city,:lat,:lng) returning id""",
            **form.model_dump(),
        ).scalar_one()
        self.sql(
            """update profiles set diet=:diet,allergens=:allergens,budget=:budget,address_id=:aid
          where owner=:uid""",
            aid=address,
            **form.model_dump(),
        )
        if previous:
            # Only the current location is retained here. Orders have their own address snapshots.
            self.sql("delete from addresses where owner=:uid and id=:aid", aid=previous)
        self.p.update(form.model_dump(), address_id=address)
        self.invalidate()
        self.sql("update conversations set picks='[]',messages='[]' where owner=:uid")
        return self.p

    def limits(self):
        x = self.p["extra"]
        budgets = [b for b in (self.p["budget"], x.get("budget")) if b is not None]
        return {
            "diets": sorted({self.p["diet"], *x.get("diets", [])} - {"any", "nonveg"}),
            "allergies": sorted(set(self.p["allergens"]) | set(x.get("allergies", []))),
            "budget": min(budgets, default=None),
            "minutes": x.get("minutes"),
            "unverified_restriction": bool(x.get("unverified_restriction")),
        }

    def constrain(self, x):
        if self.p["extra"] != x:
            self.invalidate()
            self.p["extra"] = x
            self.sql(
                "update profiles set extra=cast(:x as jsonb) where owner=:uid",
                x=json.dumps(x),
            )

    def restaurants(self, q="", cuisine="", open_only=True, min_rating=0):
        return rows(
            self.db,
            """select id,name,city,cuisine,rating,is_open,open_hours,price_band,lat,lng
             from restaurants where city=:city and (:c='' or lower(cuisine)=lower(:c))
             and (not :opened or is_open) and rating>=:rating
             and (strpos(lower(name),lower(:q))>0 or id=upper(:q)) order by rating desc,id""",
            city=self.p["city"],
            c=cuisine,
            opened=open_only,
            rating=min_rating,
            q=q.strip(),
        )

    def dishes(self, rid=None, ids=None, lock=False):
        where = "r.city=:city" if ids is None else "d.id=any(:ids)"
        if rid:
            where += " and r.id=:rid"
        sql = (
            """select d.*,r.name restaurant,r.city,r.is_open as open,r.rating as restaurant_rating,r.lat,r.lng,r.cuisine
               from dishes d join restaurants r on r.id=d.restaurant_id where """
            + where
        )
        # Keep price and availability stable between the final check and insert.
        if lock:
            sql += " for share of r,d"
        data = rows(self.db, sql, city=self.p["city"], ids=ids, rid=rid)
        for d in data:
            d["eta"] = d["prep_minutes"] + travel(d, self.p)
            del d["lat"], d["lng"]
        return data

    def validate(self, d, limits=None):
        p = limits or self.limits()
        if p["unverified_restriction"]:
            raise Rule(
                "Ordering paused. This menu cannot verify your restriction. Check ingredients with the restaurant before resetting chat limits."
            )
        if not d["open"]:
            raise Rule("Restaurant is closed.")
        if d["city"] != self.p["city"]:
            raise Rule("Outside your delivery city.")
        if any(not eligible(d, t) for t in p["diets"]):
            raise Rule("Dietary restriction.")
        conflict = set(p["allergies"]).intersection(d["allergens"])
        if conflict:
            raise Rule("Listed allergen: " + ", ".join(sorted(conflict)))
        if p["minutes"] is not None and d["eta"] > p["minutes"]:
            raise Rule("Delivery exceeds the requested time.")

    def search(
        self,
        query="",
        cuisine="",
        restaurant_id="",
        spicy=False,
        diet="any",
        exclude=None,
        max_price=None,
        max_eta=None,
        min_rating=0,
        min_spice=0,
        quantity=1,
        sort_by: Literal["recommended", "price", "eta"] = "recommended",
        max_spice: int = 5,
    ):
        if not 1 <= quantity <= 99 or not set(exclude or []) <= set(ALLERGENS):
            raise Rule("Unsupported allergen or quantity.")
        pool = []
        limits = self.limits()
        if limits["unverified_restriction"]:
            return []
        budget = limits["budget"]
        key = query.strip().upper()
        # Exact catalogue IDs can use the dish PK or restaurant index. The
        # normal checks below still enforce city, availability and preferences.
        ids = [key] if re.fullmatch(r"D[0-9]{4}", key) else None
        if re.fullmatch(r"R[0-9]{3}", key):
            if restaurant_id and restaurant_id != key:
                return []
            restaurant_id = key
        for d in self.dishes(restaurant_id, ids=ids):
            if cuisine and d["cuisine"].lower() != cuisine.lower():
                continue
            if (
                d["spice_level"] > max_spice
                or d["spice_level"] < max(min_spice, 4 if spicy else 0)
                or d["rating"] < min_rating
            ):
                continue
            if not eligible(d, "meat_only" if diet == "nonveg" else diet) or set(
                exclude or []
            ).intersection(d["allergens"]):
                continue
            if max_eta is not None and d["eta"] > max_eta:
                continue
            if max_price is not None and d["price"] > max_price:
                continue
            if budget is not None and d["price"] * quantity > budget:
                continue
            try:
                self.validate(d, limits)
            except Rule:
                continue
            pool.append(d)
        words = query.lower().split()

        def match(d, fields):
            s = " ".join(d[k] for k in fields).lower()
            return all(w in s for w in words)

        matches = [d for d in pool if match(d, ("name", "id"))]
        if not matches:
            matches = [
                d for d in pool if match(d, ("restaurant", "restaurant_id", "cuisine"))
            ]
        if sort_by in ("price", "eta"):
            return sorted(matches, key=lambda d: (d[sort_by], -d["rating"], d["id"]))
        matches.sort(
            key=lambda d: (
                d["eta"]
                - 12 * d["rating"]
                - 2 * d["restaurant_rating"]
                + d["price"] / 100,
                d["price"],
                d["id"],
            )
        )
        seen = set()
        first, other = [], []
        for d in matches:
            base = d["name"].split(" (")[0]
            (other if base in seen else first).append(d)
            seen.add(base)
        return first + other

    def lines(self, cart, lock=False):
        if not cart:
            return []
        ds = self.dishes(ids=sorted(cart), lock=lock)
        if len(ds) != len(cart):
            raise Rule("Unknown dish ID.")
        return sorted([{**d, "qty": cart[d["id"]]} for d in ds], key=lambda i: i["id"])

    def quote(self, cart=None, lock=False):
        cart = self.cart if cart is None else cart
        items = self.lines(cart, lock)
        total = minutes = 0
        for d in items:
            self.validate(d)
            if d["restaurant_id"] != items[0]["restaurant_id"]:
                raise Rule("One restaurant per cart. Clear it first to switch.")
            total += d["price"] * d["qty"]
            minutes = max(minutes, d["eta"])
        budget = self.limits()["budget"]
        if budget is not None and total > budget:
            raise Rule(
                f"₹{total:,} exceeds your ₹{budget:,} limit by ₹{total - budget:,}."
            )
        return {
            "items": items,
            "cart": cart,
            "version": self.version,
            "total": total,
            "minutes": minutes,
            "address": self.p["address"],
            "address_id": str(self.p["address_id"]),
            "city": self.p["city"],
            "lat": self.p["lat"],
            "lng": self.p["lng"],
            "limits": self.limits(),
        }

    def replace_cheaper(self, dish_id, replacement_id, quantity, version):
        # The cart is already locked by Shop. Validate the final state before
        # changing any line so a rejected swap leaves the old item intact.
        if version != self.version or self.cart.get(dish_id) != quantity:
            raise Rule("Your cart changed. Ask for fresh replacement options.")
        if replacement_id in self.cart:
            raise Rule("That dish is already in your cart.")
        old = self.lines({dish_id: quantity}, lock=True)[0]
        cart = self.cart.copy()
        del cart[dish_id]
        cart[replacement_id] = quantity
        quote = self.quote(cart, lock=True)
        new = next(d for d in quote["items"] if d["id"] == replacement_id)
        if new["restaurant_id"] != old["restaurant_id"] or new["price"] >= old["price"]:
            raise Rule("Choose a cheaper dish from the same restaurant.")
        self.sql(
            "update cart_items set dish_id=:new where owner=:uid and dish_id=:old",
            new=replacement_id,
            old=dish_id,
        )
        self.cart = cart
        self.invalidate()
        return {
            "cart": cart,
            "version": self.version,
            "total": quote["total"],
            "saved": quantity * (old["price"] - new["price"]),
        }

    def change(self, dish_id, quantity, add=False):
        cart = self.cart.copy()
        if not add and dish_id not in cart:
            raise Rule("Item is not in your cart.")
        if add and quantity <= 0:
            raise Rule("Quantity must be positive.")
        n = quantity + (cart.get(dish_id, 0) if add else 0)
        if not 0 <= n <= 99:
            raise Rule("Choose a quantity between 1 and 99.")
        if n:
            cart[dish_id] = n
            self.quote(cart)
            self.sql(
                """insert into cart_items values(:uid,:id,:qty) on conflict(owner,dish_id)
                     do update set quantity=excluded.quantity""",
                id=dish_id,
                qty=n,
            )
        else:
            cart.pop(dish_id)
            self.sql(
                "delete from cart_items where owner=:uid and dish_id=:id", id=dish_id
            )
        self.cart = cart
        self.invalidate()
        return {"cart": cart, "version": self.version}

    def clear(self):
        self.sql("delete from cart_items where owner=:uid")
        self.cart = {}
        self.invalidate()
        return {"cart": {}}

    def pending(self):
        return one(
            self.db,
            """select id::text as id, id::text as confirmation_id,quote,approvals,required,
            extract(epoch from expires)::float8 as expires from confirmations where owner=:uid
            and status='pending' and expires>clock_timestamp()""",
            uid=self.uid,
        )

    def review(self):
        if not self.cart:
            raise Rule("Your cart is empty.")
        q = self.quote()
        self.sql(
            "update confirmations set status='revoked' where owner=:uid and status='pending'"
        )
        self.sql(
            """insert into confirmations(owner,quote,required) values(:uid,cast(:q as jsonb),:n)""",
            q=json.dumps(q),
            n=2 if q["total"] > 2000 else 1,
        )
        return self.pending()

    def check_review(self, cid):
        c = self.pending()
        if not c or c["id"] != str(cid) or self.quote(lock=True) != c["quote"]:
            raise Rule("Review expired or changed. Request a fresh review.")
        return c

    def approve(self, cid, step, external=False):
        c = self.check_review(cid)
        if step != c["approvals"] + 1 or step > c["required"]:
            raise Rule("Approval step is out of date.")
        self.sql(
            "update confirmations set approvals=:step where id=:id and owner=:uid",
            step=step,
            id=cid,
        )
        if step == c["required"] and not external:
            return {"placed": self.place(cid)}
        return {"pending": self.pending()}

    def place(self, cid):
        c = self.check_review(cid)
        if c["approvals"] != c["required"]:
            raise Rule("Explicit customer approval required in the website cart.")
        q = c["quote"]
        snapshot = {k: q[k] for k in ["address_id", "city", "address", "lat", "lng"]}
        oid = self.sql(
            """insert into orders(owner,confirmation_id,restaurant_id,address_snapshot,total,minutes)
            values(:uid,:cid,:rid,cast(:addr as jsonb),:total,:eta) returning id""",
            cid=cid,
            rid=q["items"][0]["restaurant_id"],
            addr=json.dumps(snapshot),
            total=q["total"],
            eta=q["minutes"],
        ).scalar_one()
        for d in q["items"]:
            self.sql(
                "insert into order_items values(:oid,:id,cast(:item as jsonb))",
                oid=oid,
                id=d["id"],
                item=json.dumps(d),
            )
        self.sql(
            "update confirmations set status='consumed' where id=:cid and owner=:uid",
            cid=cid,
        )
        self.clear()
        self.constrain({})
        self.sql("update conversations set picks='[]' where owner=:uid")
        return self.orders(oid)[0]

    def orders(self, oid=None):
        where = " and o.id=:id" if oid else ""
        data = rows(
            self.db,
            """select o.id::text as id,extract(epoch from o.created)::float8 as created,
          o.address_snapshot->>'address' address,o.address_snapshot->>'city' city,o.minutes,o.total,o.cancelled,
          jsonb_agg(i.item order by i.dish_id) items from orders o join order_items i on i.order_id=o.id
          where o.owner=:uid"""
            + where
            + " group by o.id order by o.created desc",
            uid=self.uid,
            id=oid,
        )
        if oid and not data:
            raise Rule("Order not found.")
        for o in data:
            o["status"] = status(o)
        return data

    def cancel(self, oid):
        if self.orders(oid)[0]["status"] not in ("Placed", "Confirmed"):
            raise Rule("This order cannot be cancelled.")
        self.sql("update orders set cancelled=true where owner=:uid and id=:id", id=oid)
        return {"status": "Cancelled"}

    def menu_key(self):
        # PostgreSQL row versions change on updates, including a restaurant closing.
        # IDs also capture additions and removals. The key is only a refresh hint.
        revision = self.sql(
            """
            select md5(string_agg(concat(d.id, '/', d.xmin, '/', r.id, '/', r.xmin),
                                    ',' order by d.id))
            from dishes d join restaurants r on r.id=d.restaurant_id
            where r.city=:city
        """,
            city=self.p["city"],
        ).scalar_one()
        context = [str(self.uid), str(self.p["address_id"]), self.limits(), revision]
        return hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()

    def state(self, menu_key=None):
        if not self.p["address_id"]:
            return {"onboarding": True}
        try:
            q, error = self.quote(), None
        except Rule as exc:
            items = self.lines(self.cart)
            q, error = (
                {
                    "items": items,
                    "total": sum(d["qty"] * d["price"] for d in items),
                    "minutes": None,
                },
                str(exc),
            )
        current = self.menu_key()
        return {
            **self.p,
            "quote": q,
            "items": q["items"],
            "blocked": error,
            "limits": self.limits(),
            "menu_key": current,
            **({"menu": self.search()} if menu_key != current else {}),
            "orders": self.orders(),
            "pending": self.pending(),
            "messages": self.convo["messages"],
        }
