# Wiremit Transfers Service

[![CI](https://github.com/dwaXGamer/wiremit-transfers/actions/workflows/ci.yml/badge.svg)](https://github.com/dwaXGamer/wiremit-transfers/actions/workflows/ci.yml)

The first version of a transfers service: customers send USD to recipients they have saved. Wiremit charges 3% of the amount, never less than USD 2.00, and amounts must be between USD 10 and USD 1,000.

It has a PostgreSQL database, a REST API (Python, FastAPI), automated tests against a real database, a small web page, and a Docker setup with CI.

![The transfers page: a live fee quote before sending, and the customer's transfers below](docs/screenshot.png)

## Quick start

You need Docker (with Docker Compose).

```bash
cp .env.example .env        # then set your own DB_PASSWORD in .env
docker compose up --build
```

One command starts PostgreSQL, loads the schema and sample data, waits until the database is healthy, then starts the API.

| Open | What it is |
|---|---|
| http://localhost:8000 | The web page: create, view and cancel transfers |
| http://localhost:8000/docs | Interactive API documentation (try every endpoint in the browser) |
| http://localhost:8000/health | `{"status": "ok"}` when the API can reach the database |

If port 8000 is taken, change `API_PORT` in `.env`.

To start again with fresh sample data: `docker compose down -v`, then `docker compose up --build`. The `-v` deletes the database volume, so the schema and seed load again.

## Running the tests

**With Docker only** (nothing to install):

```bash
docker compose --profile test run --rm --build tests
```

This runs all tests inside a container against a separate `wiremit_test` database in the same PostgreSQL, so the demo data is never touched. `--build` makes sure the tests run on your latest code, not on an older test image.

**On your machine** (Python 3.12+), against any PostgreSQL that has a database whose name ends in `_test` (its contents get wiped):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
DB_HOST=localhost DB_PORT=5432 DB_NAME=wiremit_test DB_USER=... DB_PASSWORD=... pytest -v
```

The tests refuse to run on a database whose name does not end in `_test`, because they reset it before every test.

**CI:** GitHub Actions runs on every push (`.github/workflows/ci.yml`). Job 1 runs the tests against a PostgreSQL 16 service. Job 2 starts the whole stack with `docker compose` exactly as above, then checks `/health`, the web page, a valid transfer, an invalid one (expects 400) and the three reporting queries.

## Running the reporting queries (Task 1)

```bash
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < queries.sql
```

On Windows PowerShell, which does not support `<`:

```powershell
Get-Content queries.sql | docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

1. PENDING transfers older than 1 hour, with customer and recipient names
2. Total amount and fees per customer for this month, highest first
3. Customers who have never sent a transfer

The same three results are also on the web page, under **Reports**. They update as soon as you create or cancel a transfer.

The sample data uses dates relative to `now()` (for example `now() - interval '3 hours'`), so all three queries return rows on any day you run them.

## Where I focused, and why

**Backend and DevOps first, with a small web page on top.**

- **Backend**, because money has to be right. Money is exact decimals from end to end: `NUMERIC(12,2)` in the database, `Decimal` in Python, and strings in JSON (`"103.00"`), never floats. Every input is validated, every error has a clear message, and the tests run against a real PostgreSQL rather than mocks.
- **DevOps**, because I enjoy infrastructure and security. One command starts everything. The image is multi-stage and runs as a non-root user. The API container is read-only with all Linux capabilities dropped. The database is not published outside Docker's network, and CI tests both the code and the Docker setup.
- **A small web page**, so the service can be used by a person, not only by curl. It is three plain files (HTML, CSS, JavaScript) served by the API, with no framework and no build step. Its look is inspired by wiremit.com's colours, but the layout and logo are my own.

## API

| Method and path | What it does |
|---|---|
| `GET /health` | `{"status": "ok"}`, or 503 if the database can't be reached |
| `POST /transfers` | Body `{"customerId", "recipientId", "amount"}`. Checks the customer exists, the recipient belongs to them, and the amount is 10 to 1,000. Saves the transfer as PENDING and returns it with 201. Invalid input returns 400 with a clear message. |
| `GET /transfers/{id}` | One transfer, or 404 |
| `PATCH /transfers/{id}/cancel` | Cancels a PENDING transfer. 409 if it is not PENDING, 404 if it doesn't exist. |
| `GET /customers/{id}/transfers` | A customer's transfers, newest first. Optional `?status=PENDING` (or PAID, FAILED, CANCELLED). |

Extra read-only endpoints used by the web page:

| Method and path | What it does |
|---|---|
| `GET /quote?amount=` | The fee and total for an amount, without saving anything. The page calls it while you type, so the browser never does money maths. |
| `GET /customers` | Customer ids and names (no emails) |
| `GET /customers/{id}/recipients` | A customer's saved recipients |
| `GET /reports` | The three Task 1 queries, for the page's Reports section. It runs the exact SQL in `queries.sql` (one copy of each query), and leaves emails out. |

Every error has the same shape: `{"error": "message"}`, plus a `details` list (field and message) for invalid input.

## Design decisions

**The database guarantees the recipient belongs to the customer.** `transfers` has a composite foreign key on `(recipient_id, customer_id)` that references `recipients (id, customer_id)`. The API checks ownership too, but even a bug or a manual SQL insert cannot send a transfer to another customer's recipient.

**Other database rules.** `CHECK` constraints enforce the amount range, the USD 2.00 minimum fee, `total = amount + fee` and the four statuses. Emails are unique regardless of capital letters (a unique index on `lower(email)`). `ON DELETE RESTRICT` means financial records cannot disappear. There is a partial index on PENDING transfers for query (a), and an index on `(customer_id, created_at DESC)` for the transfers list.

**The fee function (Task 2).** The original had four bugs: `0.3` is 30%, not 3%; `fee == 2` compares instead of assigning, so the minimum never applied; `round(fee)` rounds to whole dollars; and floats can't store cents exactly (and Python's `round` uses banker's rounding). My version uses `Decimal`, rounds half up to the cent, then applies the minimum. It refuses floats outright. Tests cover the five cases from the brief plus edges such as 66.66, 66.84 (the first amount above the minimum) and 101.50 (where half up and banker's rounding differ).

**Cancel is one atomic statement.** `UPDATE transfers SET status = 'CANCELLED' WHERE id = $1 AND status = 'PENDING' RETURNING *`. If two cancel requests arrive at the same moment, only one can match. I tested 10 simultaneous cancels: exactly one 200 and nine 409s. If nothing was updated, a second lookup decides between 404 and 409.

**Security touches.** Real errors are logged but never shown to clients ("Internal server error" instead of SQL or stack traces). Request bodies with unknown fields are rejected, so nobody can create a transfer that is already PAID. Ids above the database's BIGINT limit are rejected with 400 instead of causing a database error. The web page has a strict Content-Security-Policy and shows API data with `textContent`, so injected HTML can never run. No secrets are committed: `.env` is ignored, and `.env.example` holds placeholders only.

## Assumptions

- Amounts may have at most 2 decimal places. 10.00 and 1,000.00 are both allowed (the range is inclusive).
- `amount` may be sent as a JSON number (`100.5`) or a string (`"100.50"`). Money is always returned as a string.
- An unknown customer or recipient in the body of `POST /transfers` is invalid input, so it returns **400**. An unknown id in the URL (`/transfers/999`, `/customers/999/transfers`) is "not found", so it returns **404**.
- The monthly totals in query (b) count PENDING and PAID transfers only. FAILED and CANCELLED transfers moved no money and earned no fee.
- "This month" means the calendar month in Harare time (`Africa/Harare`).
- `?status=` must be one of the four statuses in capitals. Anything else returns 400.
- The brief does not list columns for customers and recipients. I gave customers a name and an email, and recipients a name and an optional phone number.
- There is no authentication in this first version (see below).

## What I would do next (improvements with more time)

**The first thing I would add is idempotency keys.** On a slow mobile network, a customer taps "Send", the response gets lost, and the app retries. Today that creates two transfers and charges the customer twice. With an `Idempotency-Key` header on `POST /transfers`, the server remembers the key and returns the original transfer instead of creating a new one. For a payments company this matters more than any new feature.

Everything I would do, in order:

1. **Idempotency keys** on `POST /transfers`, so a network retry can never create the same transfer twice.
2. **Authentication and authorisation**, so a customer can only see and send their own transfers. Today any caller can act as any customer.
3. **Pagination** on the transfers list.
4. **Database migrations** (for example Alembic) instead of a single `schema.sql`.
5. **An audit trail** of every status change (who, when, from and to), and the PENDING to PAID or FAILED flow that a payment provider would trigger.
6. **UUIDs or other non-guessable public ids**, so ids don't reveal how many transfers exist.
7. **Monitoring**: structured logs, metrics and alerts (for example on PENDING transfers older than 1 hour).

## Project layout

```
schema.sql, seed.sql, queries.sql   Task 1: tables, sample data, reporting queries
app/fees.py                         Task 2: the fixed fee calculation
app/main.py                         Task 3: the API endpoints and error handling
app/models.py                       Request and response shapes (validation)
app/db.py                           Database settings from environment variables, connection pool
app/reports.py                      Loads the three queries from queries.sql for GET /reports
tests/                              Fee unit tests and API tests against real PostgreSQL
web/                                The web page (HTML, CSS, JavaScript, self-hosted Inter font)
Dockerfile, docker-compose.yml      Task 4: image and one-command startup
.github/workflows/ci.yml            CI: tests, then a full Docker smoke test
```

## Not finished

Everything in the brief is done. The items above under "What I would do next" are deliberately left out of this first version.

## How I worked

I built this with an AI assistant as a pair programmer, which the brief allows. I chose what to focus on, the backend and the Docker setup, and made the calls along the way. I tested everything against a real PostgreSQL database, including bad input, the database being down, and ten cancels arriving at the same moment.

Time spent: about 5 hours over three days, most of it on Monday evening.
