"""users-service: manages users (create, list, get, delete)."""
import os
import time
import logging

import psycopg
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s users-service %(message)s")
log = logging.getLogger(__name__)

DATABASE_URL = os.environ["DATABASE_URL"]

pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=5, kwargs={"row_factory": dict_row}, open=False)

app = FastAPI(title="users-service", version="1.0.0")

# Exposes /metrics for Prometheus (request count, latency histogram, ...)
Instrumentator(excluded_handlers=["/metrics", "/health"]).instrument(app).expose(app, include_in_schema=False)


class UserIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.on_event("startup")
def startup() -> None:
    # Retry: the database may still be starting
    for attempt in range(1, 11):
        try:
            pool.open(wait=True, timeout=5)
            with pool.connection() as conn:
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS users (
                        id SERIAL PRIMARY KEY,
                        name TEXT NOT NULL,
                        email TEXT NOT NULL UNIQUE,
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
        return {"status": "ok", "service": "users-service"}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"database unavailable: {exc}")


@app.get("/users")
def list_users():
    with pool.connection() as conn:
        return conn.execute("SELECT id, name, email, created_at FROM users ORDER BY id").fetchall()


@app.get("/users/{user_id}")
def get_user(user_id: int):
    with pool.connection() as conn:
        row = conn.execute("SELECT id, name, email, created_at FROM users WHERE id = %s", (user_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="user not found")
    return row


@app.post("/users", status_code=201)
def create_user(user: UserIn):
    try:
        with pool.connection() as conn:
            row = conn.execute(
                "INSERT INTO users (name, email) VALUES (%s, %s) RETURNING id, name, email, created_at",
                (user.name, user.email.lower()),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="email already exists")
    log.info("user created id=%s", row["id"])
    return row


@app.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int):
    with pool.connection() as conn:
        cur = conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="user not found")
