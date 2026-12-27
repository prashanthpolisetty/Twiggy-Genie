"""MCP structured output contracts. Project only the fields each operation exposes."""

from typing import Any

from typing_extensions import TypedDict

Record = dict[str, Any]


class Profile(TypedDict):
    city: str
    diet: str
    diets: list[str]
    allergies: list[str]
    budget: int | None
    minutes: int | None
    unverified_restriction: bool


class Addresses(TypedDict):
    addresses: list[dict[str, str]]


class Items(TypedDict):
    items: list[Record]


class Matches(Items):
    count: int


class Plans(TypedDict):
    plans: list[Record]
    request: Record


class Eta(TypedDict):
    eta_minutes: int
    prep_minutes: int


class Cart(TypedDict):
    cart: dict[str, int]


class Changed(Cart):
    version: int


class Updated(Changed):
    total: int
    saved: int


class Basket(Changed):
    total: int
    minutes: int


class Quote(Cart):
    items: list[Record]
    version: int
    total: int
    minutes: int
    address: str
    address_id: str
    city: str
    lat: float
    lng: float
    limits: Record


class Review(TypedDict):
    id: str
    confirmation_id: str
    quote: Quote
    approvals: int
    required: int
    expires: float
    review_url: str


class Order(TypedDict):
    id: str
    created: float
    address: str
    city: str
    minutes: int
    total: int
    cancelled: bool
    items: list[Record]
    status: str


class Receipt(Order):
    order_id: str


class Orders(TypedDict):
    orders: list[Order]


class Cancellation(TypedDict):
    status: str
