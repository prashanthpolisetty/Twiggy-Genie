from contextlib import ExitStack, asynccontextmanager, contextmanager
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import agent, auth, guests
from .commerce import ALLERGENS, CITIES, CUISINES, Diet, Profile, Rule, Shop
from .db import PUBLIC, ROOT, engine, one, setup
from .semantics import turn_context
from .tools import mcp

transport = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    setup()
    async with mcp.session_manager.run(), agent.provider.lifespan():
        yield


app = FastAPI(title="Twiggy Genie", version="1.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=3)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(PUBLIC).hostname])
app.include_router(auth.router)
app.include_router(guests.router)


@app.middleware("http")
async def access(request: Request, call_next):
    path = request.url.path
    # The browser API never enables CORS. Custom headers and strict origin checks protect writes.
    if (
        path.startswith("/api/")
        and request.method not in ("GET", "HEAD")
        and (
            (path != "/api/eval/token" and request.headers.get("x-twiggy") != "web")
            or request.headers.get("origin", PUBLIC) != PUBLIC
        )
    ):
        return JSONResponse(
            {"detail": "Rejected request origin or missing X-Twiggy header."}, 403
        )
    if path.rstrip("/") == "/mcp":
        try:
            authz = request.headers.get("authorization", "")
            if not authz.startswith("Bearer "):
                raise HTTPException(401)
            with engine.begin() as db:
                auth.identity(db, authz[7:], "mcp")
        except HTTPException:
            return JSONResponse(
                {"error": "Bearer token required"},
                401,
                headers={"WWW-Authenticate": "Bearer"},
            )
    result = await call_next(request)
    if path.startswith(("/api/", "/mcp")):
        result.headers["Cache-Control"] = "no-store"
    result.headers["Referrer-Policy"] = "no-referrer"
    result.headers["X-Content-Type-Options"] = "nosniff"
    result.headers["X-Frame-Options"] = "DENY"
    if path == "/":
        result.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
    return result


@app.exception_handler(Rule)
async def reject(request, exc):
    return JSONResponse({"detail": str(exc)}, 409)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Validation errors can contain a password, a reset code or an entire body.
    details = [
        {"msg": e["msg"], "loc": e["loc"], "type": e["type"]} for e in exc.errors()
    ]
    return JSONResponse({"detail": details}, 422)


@app.get("/")
def home():
    return FileResponse(
        ROOT / "frontend" / "index.html", headers={"Cache-Control": "no-cache"}
    )


@app.get("/health")
def health():
    with engine.connect() as db:
        return one(
            db,
            "select count(*) restaurants,(select count(*) from dishes) dishes from restaurants",
        )


def shop(request: Request):
    with engine.begin() as db:
        s = Shop(db, auth.browser(db, request))
        if not s.p["address_id"] and request.url.path not in (
            "/api/v1/profile",
            "/api/v1/state",
            "/api/v1/addresses",
        ):
            raise Rule("Save your delivery profile first.")
        yield s


Session = Depends(shop)


@app.get("/api/v1/state")
def state(s=Session, menu_key: str | None = None) -> dict:
    return {
        **s.state(menu_key),
        "account": {"name": s.user["name"], "email": s.user["email"]},
        "cities": list(CITIES),
        "centres": CITIES,
        "allergensList": ALLERGENS,
        "cuisines": CUISINES,
        "model": agent.MODEL if agent.KEY else None,
    }


@app.get("/api/v1/profile")
def get_profile(s=Session):
    return s.p


@app.put("/api/v1/profile")
def profile(form: Profile, s=Session):
    return s.save(form)


@app.get("/api/v1/addresses")
def addresses(s=Session):
    return (
        s.sql("select id,label,city,lat,lng from addresses where owner=:uid")
        .mappings()
        .all()
    )


@app.get("/api/v1/restaurants")
def restaurants(
    query: str = "",
    cuisine: str = "",
    open_only: bool = True,
    min_rating: float = 0,
    s=Session,
):
    return s.restaurants(query, cuisine, open_only, min_rating)


@app.get("/api/v1/restaurants/{rid}")
def restaurant(rid: str, s=Session):
    r = next((r for r in s.restaurants(open_only=False) if r["id"] == rid), None)
    if not r:
        raise HTTPException(404, "Restaurant not found.")
    return r


@app.get("/api/v1/restaurants/{rid}/menu")
def menu(rid: str, s=Session):
    return {"restaurant": restaurant(rid, s), "items": s.search(restaurant_id=rid)}


@app.get("/api/v1/dishes/search")
def search(
    query: str = "",
    cuisine: str = "",
    restaurant_id: str = "",
    diet: Diet = "any",
    exclude: Annotated[list[str] | None, Query()] = None,
    max_price: int | None = None,
    max_eta: int | None = None,
    min_rating: float = 0,
    min_spice: int = 0,
    spicy: bool = False,
    s=Session,
):
    return s.search(
        query,
        cuisine,
        restaurant_id,
        spicy,
        diet,
        exclude,
        max_price,
        max_eta,
        min_rating,
        min_spice,
    )


@app.get("/api/v1/dishes/{dish_id}/eta")
def eta(dish_id: str, s=Session):
    return {"minutes": s.quote({dish_id: 1})["minutes"]}


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Quantity(Data):
    quantity: int = Field(strict=True, ge=0, le=99)


class Item(Quantity):
    dish_id: str = Field(pattern=r"^D\d{4}$")


class Approval(Data):
    step: int = Field(ge=1, le=2)
    external: bool = False


class Order(Data):
    confirmation_id: UUID


class Message(Data):
    request_id: UUID | None = None
    plan_id: str | None = Field(None, pattern=r"^[a-f0-9]{20}$")
    text: str = Field(min_length=1, max_length=500, pattern=r"\S")


@app.get("/api/v1/cart")
@app.post("/api/v1/cart/quote")
def cart(s=Session):
    return s.quote()


@app.post("/api/v1/cart/items")
def add(item: Item, s=Session):
    return s.change(item.dish_id, item.quantity, True)


@app.patch("/api/v1/cart/items/{dish_id}")
def change(dish_id: str, item: Quantity, s=Session):
    return s.change(dish_id, item.quantity)


@app.delete("/api/v1/cart/items/{dish_id}")
def remove(dish_id: str, s=Session):
    return s.change(dish_id, 0)


@app.delete("/api/v1/cart")
def clear(s=Session):
    return s.clear()


@app.post("/api/v1/confirmations")
def review(s=Session):
    return s.review()


@app.delete("/api/v1/confirmations")
def discard(s=Session):
    s.invalidate()
    return {"ok": True}


@app.post("/api/v1/confirmations/{cid}/approve")
def approve(cid: UUID, data: Approval, s=Session):
    return s.approve(cid, data.step, data.external)


@app.post("/api/v1/orders")
def place(order: Order, s=Session):
    return s.place(order.confirmation_id)


@app.get("/api/v1/orders")
def orders(s=Session):
    return s.orders()


@app.get("/api/v1/orders/{oid}")
def get_order(oid: UUID, s=Session):
    return s.orders(oid)[0]


@app.post("/api/v1/orders/{oid}/cancel")
def cancel(oid: UUID, s=Session):
    return s.cancel(oid)


@app.post("/api/v1/chat")
def chat(data: Message, request: Request):
    # Check access before extraction. Release the connection while the model runs.
    with engine.begin() as db:
        user = auth.browser(db, request)
        context = one(
            db,
            """select p.address_id,a.label as address,c.version,v.picks,
              v.messages->-1->'memory' as memory,
              (select jsonb_object_agg(dish_id,quantity) from cart_items where owner=p.owner) as cart
              from profiles p join carts c using(owner) join conversations v using(owner)
              left join addresses a on a.id=p.address_id and a.owner=p.owner where p.owner=:uid""",
            uid=user["id"],
        )
        if not context["address_id"]:
            raise Rule("Save your delivery profile first.")
    auth.limit("chat:" + str(user["id"]), 30, 60)
    with ExitStack() as transaction:
        # Re-authenticate and lock the latest cart only after extraction.
        def open_shop():
            return transaction.enter_context(contextmanager(shop)(request))

        return agent.chat(
            open_shop,
            data.text,
            data.plan_id,
            str(data.request_id) if data.request_id else None,
            context=turn_context(context, data.text),
        )


@app.delete("/api/v1/chat/filters")
def reset_filters(s=Session):
    s.constrain({})
    # Keep the transcript but stop resolving old options after a reset.
    s.sql("""update conversations set picks='[]', messages=case when jsonb_array_length(messages)>0
        then messages || '[{"text":"Temporary filters cleared. Saved preferences still apply."}]'::jsonb
        else messages end where owner=:uid""")
    return {"ok": True}


@app.delete("/api/v1/chat")
def reset_chat(s=Session):
    s.constrain({})
    s.sql("update conversations set picks='[]',messages='[]' where owner=:uid")
    return {"ok": True}


app.mount(
    "/static", StaticFiles(directory=ROOT / "frontend" / "static", check_dir=False)
)
app.mount("/", transport)
