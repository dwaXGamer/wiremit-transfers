"""Database connection settings and the connection pool."""

import os
from collections.abc import Iterator

from fastapi import Request
from psycopg import Connection
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def conninfo() -> str:
    """Build the connection string from environment variables (see .env.example)."""
    return make_conninfo(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "wiremit"),
        user=os.getenv("DB_USER", "wiremit"),
        password=os.getenv("DB_PASSWORD", ""),
        connect_timeout=3,
    )


def create_pool() -> ConnectionPool:
    # A pool keeps a few connections open and reuses them, instead of
    # opening a new connection (slow) for every request.
    return ConnectionPool(
        conninfo(),
        min_size=1,
        max_size=10,
        timeout=5,  # seconds a request waits for a free connection
        open=False,
        kwargs={"row_factory": dict_row},  # rows come back as dicts: row["status"]
    )


def get_conn(request: Request) -> Iterator[Connection]:
    """Lend one connection to a request.

    When the request finishes, the transaction is committed. If it raised an
    error, everything it did is rolled back instead.
    """
    with request.app.state.pool.connection() as conn:
        yield conn
