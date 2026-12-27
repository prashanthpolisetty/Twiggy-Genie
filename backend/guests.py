"""Disposable, isolated accounts for the competition API and web demo."""

from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import auth
from .commerce import ALLERGENS, CITIES, Profile, Shop
from .db import engine, one, query

router = APIRouter()
LIFETIME = 3600


class EvalProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = Field(max_length=14)
    city: str = Field(min_length=1, max_length=50)
    budget: int | None = Field(None, strict=True, ge=1, le=1000000)

    @field_validator("city")
    @classmethod
    def supported_city(cls, value):
        city = value.title()
        if city not in CITIES:
            raise ValueError("Choose a supported delivery city.")
        return city

    @field_validator("allergens")
    @classmethod
    def supported_allergens(cls, values):
        aliases = {"peanuts": "peanut", "tree_nuts": "tree_nut", "milk": "dairy", "eggs": "egg"}
        normalized = set()
        for item in values:
            key = item.lower().replace(" ", "_").replace("-", "_")
            key = aliases.get(key, key)
            if key not in ALLERGENS:
                raise ValueError("Unsupported allergen. No profile created.")
            normalized.add(key)
        return sorted(normalized)


class EvalToken(BaseModel):
    token: str


def fresh_user(db, profile):
    # Only our reserved, non-deliverable domain can be pruned. Never reuse a
    # caller's identity or a shared demo account. Child rows cascade on expiry.
    query(db, """delete from users where id in (
        select id from users where email like '%@guest.twiggy.invalid'
        and created < now() - interval '24 hours' order by created limit 20
    )""")
    user = one(db, """insert into users(name,email,password_hash,verified)
        values('Demo guest',:email,:ph,true) returning id,name,email""",
        email=f"{uuid4().hex}@guest.twiggy.invalid", ph=auth.dummy)
    for table in ("profiles", "carts", "conversations"):
        query(db, f"insert into {table}(owner) values(:uid)", uid=user["id"])
    lat, lng = CITIES[profile.city]
    Shop(db, user).save(Profile(
        address="Demo city centre", city=profile.city, lat=lat, lng=lng,
        diet="egg" if profile.diet == "eggetarian" else profile.diet,
        allergens=profile.allergens, budget=profile.budget,
    ))
    return user["id"]


@router.post("/api/eval/token", response_model=EvalToken)
def evaluation_token(profile: EvalProfile, request: Request):
    """Create a fresh simulated customer. Never grants a browser session."""
    auth.limit("eval:" + request.client.host, 100, 900)
    with engine.begin() as db:
        uid = fresh_user(db, profile)
        return {"token": auth.issue(db, uid, "mcp", LIFETIME, "read cart order simulation")}


@router.post("/api/v1/auth/demo")
def demo(request: Request, response: Response):
    """Give a visitor a fresh web cart without changing any registered account."""
    if request.cookies.get(auth.COOKIE):
        with engine.begin() as db:
            try:
                auth.browser(db, request)
            except HTTPException as exc:
                if exc.status_code != 401:
                    raise
            else:
                raise HTTPException(409, "Sign out before starting a new demo.")
    auth.limit("demo:" + request.client.host, 20, 900)
    with engine.begin() as db:
        uid = fresh_user(db, EvalProfile(city="Hyderabad", diet="veg", allergens=[]))
        raw = auth.issue(db, uid, "session", LIFETIME)
    response.set_cookie(auth.COOKIE, raw, max_age=LIFETIME, secure=auth.SECURE,
                        httponly=True, samesite="strict", path="/")
    return {"authenticated": True}
