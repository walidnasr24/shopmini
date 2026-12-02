"""orders-service: manages orders. Checks with users-service that the user exists."""
import os
import time
import logging
from typing import Optional

import httpx
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from prometheus_client import Counter
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s orders-service %(message)s")
log = logging.getLogger(__name__)

DATABASE_URL = os.environ["DATABASE_URL"]
USERS_SERVICE_URL = os.environ.get("USERS_SERVICE_URL", "http://users-service:8000")

pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=5, kwargs={"row_factory": dict_row}, open=False)

app = FastAPI(title="orders-service", version="1.0.0")
Instrumentator(excluded_handlers=["/metrics", "/health"]).instrument(app).expose(app, include_in_schema=False)

# Business metrics, visible in Grafana
ORDERS_CREATED = Counter("orders_created", "Number of orders created")
USERS_SERVICE_ERRORS = Counter("users_service_call_errors", "Failed calls from orders-service to users-service")


class OrderIn(BaseModel):
    user_id: int = Field(gt=0)
    product: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0, le=1000)


@app.on_event("startup")
def startup() -> None:
    for attempt in range(1, 11):
        try:
            pool.open(wait=True, timeout=5)
            with pool.connection() as conn:
                # user_id is not a foreign key: each service owns its own database
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS orders (
                        id SERIAL PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        product TEXT NOT NULL,
                        quantity INTEGER NOT NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                    )"""
                )
            log.info("database ready")
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("database not ready (attempt %s/10): %s", attempt, exc)
            time.sleep(3)
    raise RuntimeError("could not connect to database")


@app.on_event("shutdown")
def shutdown() -> None:
    pool.close()


@app.get("/health")
def health():
    try:
        with pool.connection() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok", "service": "orders-service"}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"database unavailable: {exc}")


@app.get("/orders")
def list_orders(user_id: Optional[int] = None):
    with pool.connection() as conn:
        if user_id is None:
            return conn.execute("SELECT * FROM orders ORDER BY id").fetchall()
        return conn.execute("SELECT * FROM orders WHERE user_id = %s ORDER BY id", (user_id,)).fetchall()


@app.get("/orders/{order_id}")
def get_order(order_id: int):
    with pool.connection() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id = %s", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="order not found")
    return row


@app.post("/orders", status_code=201)
def create_order(order: OrderIn):
    # Service-to-service call over the internal Docker network
    try:
        resp = httpx.get(f"{USERS_SERVICE_URL}/users/{order.user_id}", timeout=3)
    except httpx.HTTPError as exc:
        USERS_SERVICE_ERRORS.inc()
        log.error("users-service unreachable: %s", exc)
        raise HTTPException(status_code=503, detail="users-service unavailable")
    if resp.status_code == 404:
        raise HTTPException(status_code=400, detail="user does not exist")
    if resp.status_code != 200:
        USERS_SERVICE_ERRORS.inc()
        raise HTTPException(status_code=502, detail="unexpected answer from users-service")

    with pool.connection() as conn:
        row = conn.execute(
            "INSERT INTO orders (user_id, product, quantity) VALUES (%s, %s, %s) RETURNING *",
            (order.user_id, order.product, order.quantity),
        ).fetchone()
    ORDERS_CREATED.inc()
    log.info("order created id=%s user_id=%s", row["id"], order.user_id)
    return row
