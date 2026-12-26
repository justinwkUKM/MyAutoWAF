"""Forma storefront. The browser keeps the basket, PostgreSQL owns prices and stock."""
import os
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import Cookie, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/assets", StaticFiles(directory="public"), name="assets")
RECEIPT = "id, created_at, delivery, items, subtotal, shipping"
FREE_FROM = 30000
DELIVERY = 1500


def database():
    return psycopg.connect(connect_timeout=4, row_factory=dict_row,
                           options="-c statement_timeout=5000")


@app.exception_handler(psycopg.Error)
async def store_offline(request, error):
    return JSONResponse({"detail": "The shop is temporarily unavailable. Please try again."}, 503)


@app.middleware("http")
async def response_policy(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/")
def home():
    return FileResponse("public/index.html")


@app.get("/api/products")
def catalog(response: Response, forma_session: UUID | None = Cookie(default=None)):
    with database() as db:
        products = db.execute("SELECT * FROM products ORDER BY tile").fetchall()
    if not forma_session:
        response.set_cookie("forma_session", str(uuid4()), httponly=True, samesite="lax",
                            secure=bool(os.getenv("K_SERVICE")), max_age=60 * 60 * 24 * 30)
    return {"products": products, "delivery": DELIVERY, "free_from": FREE_FROM}


@app.get("/api/products/{sku}")
def product(sku: str):
    with database() as db:
        item = db.execute("SELECT * FROM products WHERE sku = %s", (sku,)).fetchone()
    if not item:
        raise HTTPException(404, "Product unavailable.")
    return item


class Checkout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: UUID
    delivery: Literal["collect", "ship"]
    quantities: dict[str, int] = Field(min_length=1, max_length=50)


@app.get("/api/orders")
def orders(forma_session: UUID | None = Cookie(default=None)):
    if not forma_session:
        return []
    with database() as db:
        return db.execute(f"SELECT {RECEIPT} FROM orders WHERE session_id = %s "
                          "ORDER BY created_at DESC LIMIT 20", (forma_session,)).fetchall()


@app.post("/api/orders", status_code=201)
def checkout(order: Checkout, forma_session: UUID | None = Cookie(default=None)):
    if not forma_session:
        raise HTTPException(400, "Refresh the shop to start a new session.")
    if any(not 1 <= count <= 10 for count in order.quantities.values()):
        raise HTTPException(422, "Choose 1 to 10 of each item.")
    with database() as db:
        # Lock rows in the same order for all checkouts. Duplicate submissions
        # wait for the first transaction and receive the same receipt.
        rows = db.execute("SELECT * FROM products WHERE sku = ANY(%s) ORDER BY sku FOR UPDATE",
                          (list(order.quantities),)).fetchall()
        previous = db.execute(f"SELECT {RECEIPT}, session_id FROM orders WHERE id = %s",
                              (order.order_id,)).fetchone()
        if previous:
            if (previous.pop("session_id") != forma_session or previous["delivery"] != order.delivery
                    or {i["sku"]: i["quantity"] for i in previous["items"]} != order.quantities):
                raise HTTPException(409, "Order reference already used. Reopen your bag.")
            return previous
        if len(rows) != len(order.quantities):
            raise HTTPException(409, "An item is no longer available.")
        items, subtotal = [], 0
        for row in rows:
            quantity = order.quantities[row["sku"]]
            if quantity > row["stock"]:
                raise HTTPException(409, f"Only {row['stock']} left for {row['name']}. Update your bag.")
            db.execute("UPDATE products SET stock = stock - %s WHERE sku = %s", (quantity, row["sku"]))
            subtotal += quantity * row["price"]
            items.append({"sku": row["sku"], "name": row["name"], "quantity": quantity,
                          "price": row["price"]})
        shipping = 0 if order.delivery == "collect" or subtotal >= FREE_FROM else DELIVERY
        return db.execute(
            "INSERT INTO orders (id,session_id,delivery,items,subtotal,shipping) "
            f"VALUES (%s,%s,%s,%s,%s,%s) RETURNING {RECEIPT}",
            (order.order_id, forma_session, order.delivery, Jsonb(items), subtotal, shipping)
        ).fetchone()
