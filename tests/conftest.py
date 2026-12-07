"""Test setup: a real PostgreSQL database, reset to the sample data before every API test."""

import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent

# Tests wipe the database, so they default to (and insist on) a separate test database.
os.environ.setdefault("DB_NAME", "wiremit_test")


@pytest.fixture(scope="session")
def db_conn():
    from app.db import conninfo

    if not os.environ["DB_NAME"].endswith("_test"):
        pytest.exit("Refusing to run: DB_NAME must end in _test, because the tests delete all data.")

    with psycopg.connect(conninfo(), autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        conn.execute((ROOT / "schema.sql").read_text())
        yield conn


@pytest.fixture(scope="session")
def app_client(db_conn):
    from app.main import app

    with TestClient(app) as client:  # "with" runs startup and shutdown (opens the pool)
        yield client


@pytest.fixture
def client(app_client, db_conn):
    """A client with the database freshly reset to seed.sql."""
    db_conn.execute("TRUNCATE transfers, recipients, customers RESTART IDENTITY CASCADE")
    db_conn.execute((ROOT / "seed.sql").read_text())
    return app_client
