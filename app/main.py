"""Wiremit transfers API."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path as FilePath
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import Connection, OperationalError
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.db import create_pool, get_conn
from app.fees import calculate_fee
from app.reports import MONTHLY_TOTALS, NEVER_SENT, PENDING_OVER_ONE_HOUR
from app.models import (
    MAX_BIGINT,
    Amount,
    Customer,
    Quote,
    Recipient,
    Reports,
    Status,
    Transfer,
    TransferCreate,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("wiremit")

Conn = Annotated[Connection, Depends(get_conn)]
PathId = Annotated[int, Path(gt=0, le=MAX_BIGINT)]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = create_pool()
    # wait=False: the API still starts if the database is down, and /health reports it
    app.state.pool.open(wait=False)
    yield
    app.state.pool.close()


app = FastAPI(title="Wiremit Transfers API", version="1.0.0", lifespan=lifespan)

WEB_DIR = FilePath(__file__).resolve().parent.parent / "web"
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    # The browser must check with the server before reusing a saved copy
    # (a cheap 304 if nothing changed), so it never shows an old page or old data.
    response.headers["Cache-Control"] = "no-cache"
    # The web page may only load scripts and styles from this server: no inline
    # code, no third parties, so injected <script> tags cannot run.
    # /docs is left out because FastAPI's docs page loads Swagger UI from a CDN.
    if not request.url.path.startswith(DOCS_PATHS):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
    return response


# ---------------------------------------------------------------- error responses
# Every error has the same shape: {"error": "message"}, plus "details" for bad input.


@app.exception_handler(RequestValidationError)
def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default is 422. The brief asks for 400 with a clear message.
    details = [
        {
            "field": ".".join(str(part) for part in err["loc"][1:]) or err["loc"][0],
            "message": err["msg"],
        }
        for err in exc.errors()
    ]
    return JSONResponse(status_code=400, content={"error": "Invalid request", "details": details})


@app.exception_handler(StarletteHTTPException)
def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


@app.exception_handler(PoolTimeout)
@app.exception_handler(OperationalError)
def database_down(request: Request, exc: Exception) -> JSONResponse:
    logger.error("database unavailable: %s", exc)
    return JSONResponse(status_code=503, content={"error": "Service temporarily unavailable"})


@app.exception_handler(Exception)
def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    # Log the real error for us, but never show internals (SQL, stack traces) to the client.
    logger.exception("unexpected error")
    return JSONResponse(status_code=500, content={"error": "Internal server error"})


# ---------------------------------------------------------------- endpoints


@app.get("/health")
def health(request: Request):
    try:
        with request.app.state.pool.connection(timeout=2) as conn:
            conn.execute("SELECT 1")
    except Exception as exc:
        logger.warning("health check failed: %s", exc)
        return JSONResponse(status_code=503, content={"status": "error", "error": "Database unreachable"})
    return {"status": "ok"}


@app.get("/quote", response_model=Quote)
def quote(amount: Annotated[Amount, Query()]):
    """Fee and total for an amount, without creating anything.

    The web page calls this while you type, so the browser never does money
    maths itself: the fee rule lives in one place (app/fees.py).
    """
    fee = calculate_fee(amount)
    return Quote(amount=amount, fee=fee, total=amount + fee)


@app.post("/transfers", status_code=201, response_model=Transfer)
def create_transfer(body: TransferCreate, conn: Conn):
    customer = conn.execute("SELECT id FROM customers WHERE id = %s", (body.customer_id,)).fetchone()
    if customer is None:
        raise HTTPException(400, f"Customer {body.customer_id} does not exist")

    recipient = conn.execute(
        "SELECT customer_id FROM recipients WHERE id = %s", (body.recipient_id,)
    ).fetchone()
    if recipient is None:
        raise HTTPException(400, f"Recipient {body.recipient_id} does not exist")
    if recipient["customer_id"] != body.customer_id:
        raise HTTPException(
            400, f"Recipient {body.recipient_id} does not belong to customer {body.customer_id}"
        )

    fee = calculate_fee(body.amount)
    return conn.execute(
        """
        INSERT INTO transfers (customer_id, recipient_id, amount, fee, total, status)
        VALUES (%s, %s, %s, %s, %s, 'PENDING')
        RETURNING *
        """,
        (body.customer_id, body.recipient_id, body.amount, fee, body.amount + fee),
    ).fetchone()


@app.get("/transfers/{transfer_id}", response_model=Transfer)
def get_transfer(transfer_id: PathId, conn: Conn):
    transfer = conn.execute("SELECT * FROM transfers WHERE id = %s", (transfer_id,)).fetchone()
    if transfer is None:
        raise HTTPException(404, f"Transfer {transfer_id} not found")
    return transfer


@app.patch("/transfers/{transfer_id}/cancel", response_model=Transfer)
def cancel_transfer(transfer_id: PathId, conn: Conn):
    # One atomic statement: check and change in a single step. If two cancel
    # requests arrive at the same moment, only one can match status = 'PENDING'.
    cancelled = conn.execute(
        """
        UPDATE transfers SET status = 'CANCELLED'
        WHERE id = %s AND status = 'PENDING'
        RETURNING *
        """,
        (transfer_id,),
    ).fetchone()
    if cancelled is not None:
        return cancelled

    # Nothing changed: find out why, to pick the right error.
    existing = conn.execute("SELECT status FROM transfers WHERE id = %s", (transfer_id,)).fetchone()
    if existing is None:
        raise HTTPException(404, f"Transfer {transfer_id} not found")
    raise HTTPException(
        409, f"Transfer {transfer_id} is {existing['status']}, only PENDING transfers can be cancelled"
    )


@app.get("/customers", response_model=list[Customer])
def list_customers(conn: Conn):
    """Used by the web page to fill the customer picker."""
    return conn.execute("SELECT id, full_name FROM customers ORDER BY id").fetchall()


@app.get("/customers/{customer_id}/recipients", response_model=list[Recipient])
def list_customer_recipients(customer_id: PathId, conn: Conn):
    """Used by the web page to fill the recipient picker."""
    customer = conn.execute("SELECT id FROM customers WHERE id = %s", (customer_id,)).fetchone()
    if customer is None:
        raise HTTPException(404, f"Customer {customer_id} not found")
    return conn.execute(
        "SELECT id, customer_id, full_name FROM recipients WHERE customer_id = %s ORDER BY full_name",
        (customer_id,),
    ).fetchall()


@app.get("/customers/{customer_id}/transfers", response_model=list[Transfer])
def list_customer_transfers(customer_id: PathId, conn: Conn, status: Status | None = None):
    customer = conn.execute("SELECT id FROM customers WHERE id = %s", (customer_id,)).fetchone()
    if customer is None:
        raise HTTPException(404, f"Customer {customer_id} not found")

    sql = "SELECT * FROM transfers WHERE customer_id = %s"
    params: list = [customer_id]
    if status is not None:
        sql += " AND status = %s"
        params.append(status.value)
    sql += " ORDER BY created_at DESC, id DESC"  # id breaks ties between equal times
    return conn.execute(sql, params).fetchall()


@app.get("/reports", response_model=Reports)
def get_reports(conn: Conn):
    """The three Task 1 queries from queries.sql, for the web page. Read only."""
    return {
        "pending_over_one_hour": conn.execute(PENDING_OVER_ONE_HOUR).fetchall(),
        "monthly_totals": conn.execute(MONTHLY_TOTALS).fetchall(),
        "never_sent": conn.execute(NEVER_SENT).fetchall(),
    }


# The web page (web/index.html) is served at "/". Mounted last, so the API routes above win.
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
