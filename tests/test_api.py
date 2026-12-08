"""API tests. They use the sample data from seed.sql:

customer 1 (Grace) owns recipients 1 and 2, customer 2 (Tinashe) owns recipient 3,
customer 4 (Ruvimbo) has no transfers. Transfer 1 is PENDING, transfer 4 is PAID.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from psycopg import OperationalError


def new_transfer(**overrides):
    body = {"customerId": 1, "recipientId": 1, "amount": 100}
    body.update(overrides)
    return body


# ---------------------------------------------------------------- GET /health


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_reports_database_down(client, monkeypatch):
    class BrokenPool:
        def connection(self, timeout=None):
            raise OperationalError("connection refused")

    monkeypatch.setattr(client.app.state, "pool", BrokenPool())
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "error"


# ---------------------------------------------------------------- POST /transfers


def test_create_transfer(client):
    response = client.post("/transfers", json=new_transfer(amount=100))
    assert response.status_code == 201
    body = response.json()
    assert body["customerId"] == 1
    assert body["recipientId"] == 1
    assert body["amount"] == "100.00"
    assert body["fee"] == "3.00"
    assert body["total"] == "103.00"
    assert body["status"] == "PENDING"

    # it was really saved
    saved = client.get(f"/transfers/{body['id']}")
    assert saved.status_code == 200
    assert saved.json() == body


@pytest.mark.parametrize(
    ("amount", "fee", "total"),
    [
        (10, "2.00", "12.00"),  # lowest allowed amount, minimum fee
        (66.67, "2.00", "68.67"),  # the brief's tricky case, sent as a JSON number
        ("101.50", "3.05", "104.55"),  # amount as a string, rounds half up
        (1000, "30.00", "1030.00"),  # highest allowed amount
    ],
)
def test_create_transfer_fee_and_total(client, amount, fee, total):
    response = client.post("/transfers", json=new_transfer(amount=amount))
    assert response.status_code == 201
    assert response.json()["fee"] == fee
    assert response.json()["total"] == total


@pytest.mark.parametrize(
    ("amount", "reason"),
    [
        (9.99, "below 10"),
        (1000.01, "above 1000"),
        (-50, "negative"),
        (0, "zero"),
        (10.005, "more than 2 decimal places"),
        ("abc", "not a number"),
        (None, "null"),
        ("NaN", "not a number"),
        (True, "boolean"),
    ],
)
def test_create_transfer_rejects_bad_amount(client, amount, reason):
    response = client.post("/transfers", json=new_transfer(amount=amount))
    assert response.status_code == 400, reason
    assert response.json()["error"] == "Invalid request"
    assert response.json()["details"][0]["field"] == "amount"


def test_create_transfer_rejects_missing_fields(client):
    response = client.post("/transfers", json={"amount": 100})
    assert response.status_code == 400
    fields = {d["field"] for d in response.json()["details"]}
    assert fields == {"customerId", "recipientId"}


@pytest.mark.parametrize("bad_id", ["1", 1.5, -1, 0, True])
def test_create_transfer_rejects_bad_ids(client, bad_id):
    response = client.post("/transfers", json=new_transfer(customerId=bad_id))
    assert response.status_code == 400


def test_create_transfer_rejects_unknown_fields(client):
    response = client.post("/transfers", json=new_transfer(status="PAID"))
    assert response.status_code == 400


def test_create_transfer_rejects_broken_json(client):
    response = client.post(
        "/transfers", content="{not json", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 400


def test_create_transfer_unknown_customer(client):
    response = client.post("/transfers", json=new_transfer(customerId=999))
    assert response.status_code == 400
    assert response.json() == {"error": "Customer 999 does not exist"}


def test_create_transfer_unknown_recipient(client):
    response = client.post("/transfers", json=new_transfer(recipientId=999))
    assert response.status_code == 400
    assert response.json() == {"error": "Recipient 999 does not exist"}


def test_create_transfer_to_another_customers_recipient(client):
    # recipient 3 belongs to customer 2, not customer 1
    response = client.post("/transfers", json=new_transfer(customerId=1, recipientId=3))
    assert response.status_code == 400
    assert response.json() == {"error": "Recipient 3 does not belong to customer 1"}


# ---------------------------------------------------------------- GET /transfers/{id}


def test_get_transfer(client):
    response = client.get("/transfers/1")
    assert response.status_code == 200
    assert response.json()["id"] == 1
    assert response.json()["status"] == "PENDING"


def test_get_transfer_not_found(client):
    response = client.get("/transfers/999")
    assert response.status_code == 404
    assert response.json() == {"error": "Transfer 999 not found"}


@pytest.mark.parametrize("bad_id", ["abc", "0", "-1", "99999999999999999999"])
def test_get_transfer_bad_id(client, bad_id):
    assert client.get(f"/transfers/{bad_id}").status_code == 400


# ---------------------------------------------------------------- PATCH /transfers/{id}/cancel


def test_cancel_pending_transfer(client):
    response = client.patch("/transfers/1/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"
    assert client.get("/transfers/1").json()["status"] == "CANCELLED"


def test_cancel_twice_gives_409(client):
    assert client.patch("/transfers/1/cancel").status_code == 200
    second = client.patch("/transfers/1/cancel")
    assert second.status_code == 409
    assert "CANCELLED" in second.json()["error"]


def test_cancel_paid_transfer_gives_409(client):
    response = client.patch("/transfers/4/cancel")  # transfer 4 is PAID
    assert response.status_code == 409
    assert response.json() == {"error": "Transfer 4 is PAID, only PENDING transfers can be cancelled"}
    assert client.get("/transfers/4").json()["status"] == "PAID"  # unchanged


def test_cancel_missing_transfer_gives_404(client):
    assert client.patch("/transfers/999/cancel").status_code == 404


# ---------------------------------------------------------------- GET /customers/{id}/transfers


def test_list_customer_transfers_newest_first(client):
    response = client.get("/customers/1/transfers")
    assert response.status_code == 200
    transfers = response.json()
    assert len(transfers) == 5  # customer 1 has 5 transfers in seed.sql
    assert all(t["customerId"] == 1 for t in transfers)
    times = [t["createdAt"] for t in transfers]
    assert times == sorted(times, reverse=True)


def test_list_customer_transfers_status_filter(client):
    response = client.get("/customers/1/transfers", params={"status": "PENDING"})
    assert response.status_code == 200
    assert [t["id"] for t in response.json()] == [3, 2, 1]  # newest first


def test_list_customer_transfers_invalid_status(client):
    response = client.get("/customers/1/transfers", params={"status": "DONE"})
    assert response.status_code == 400
    assert response.json()["details"][0]["field"] == "status"


def test_list_customer_with_no_transfers(client):
    response = client.get("/customers/4/transfers")
    assert response.status_code == 200
    assert response.json() == []


def test_list_unknown_customer_gives_404(client):
    response = client.get("/customers/999/transfers")
    assert response.status_code == 404


# ---------------------------------------------------------------- endpoints for the web page


def test_list_customers(client):
    response = client.get("/customers")
    assert response.status_code == 200
    assert response.json()[0] == {"id": 1, "fullName": "Grace Thompson"}
    assert "email" not in response.json()[0]  # names only, no personal contact details


def test_list_customer_recipients(client):
    response = client.get("/customers/1/recipients")
    assert response.status_code == 200
    assert {r["id"] for r in response.json()} == {1, 2}
    assert all(r["customerId"] == 1 for r in response.json())


def test_list_recipients_unknown_customer_gives_404(client):
    assert client.get("/customers/999/recipients").status_code == 404


def test_web_page_is_served_with_security_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "<title>Transfers</title>" in response.text
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-cache"


def test_api_docs_still_work(client):
    response = client.get("/docs")
    assert response.status_code == 200
    assert "Content-Security-Policy" not in response.headers


# ---------------------------------------------------------------- GET /quote


def test_quote(client):
    response = client.get("/quote", params={"amount": "101.50"})
    assert response.status_code == 200
    assert response.json() == {"amount": "101.50", "fee": "3.05", "total": "104.55"}


def test_quote_uses_minimum_fee(client):
    assert client.get("/quote", params={"amount": "10"}).json()["fee"] == "2.00"


@pytest.mark.parametrize("amount", ["5", "1000.01", "abc", "10.005", ""])
def test_quote_rejects_bad_amount(client, amount):
    response = client.get("/quote", params={"amount": amount})
    assert response.status_code == 400
    assert response.json()["details"][0]["field"] == "amount"


# ---------------------------------------------------------------- GET /reports (queries.sql)


def test_reports_pending_over_one_hour(client):
    rows = client.get("/reports").json()["pendingOverOneHour"]
    # Transfers 1 (3 hours old) and 2 (90 minutes). Transfer 3 is only 10 minutes old.
    assert [r["id"] for r in rows] == [1, 2]
    assert rows[0]["customer"] == "Grace Thompson"
    assert rows[0]["recipient"] == "Kuda Banda"
    assert rows[0]["total"] == "103.00"


def test_reports_monthly_totals(client):
    harare_now = datetime.now(ZoneInfo("Africa/Harare"))
    if harare_now.day == 1 and harare_now.hour < 8:
        pytest.skip("seed transfers from the last 7 hours may fall in last month")
    rows = client.get("/reports").json()["monthlyTotals"]
    # FAILED (500) and CANCELLED (300) transfers are not counted.
    assert rows == [
        {"id": 2, "fullName": "Tinashe Moyo", "totalAmount": "1250.50", "totalFees": "37.52"},
        {"id": 1, "fullName": "Grace Thompson", "totalAmount": "216.67", "totalFees": "7.00"},
        {"id": 3, "fullName": "James Carter", "totalAmount": "10.00", "totalFees": "2.00"},
    ]


def test_reports_never_sent_shares_no_email(client):
    rows = client.get("/reports").json()["neverSent"]
    assert rows == [{"id": 4, "fullName": "Ruvimbo Dube"}]


def test_reports_follow_a_cancel(client):
    client.patch("/transfers/1/cancel")
    rows = client.get("/reports").json()["pendingOverOneHour"]
    assert [r["id"] for r in rows] == [2]


def test_queries_file_must_hold_three_queries(tmp_path):
    from app.reports import load_queries

    broken = tmp_path / "queries.sql"
    broken.write_text("-- only one\nSELECT 1;\n")
    with pytest.raises(RuntimeError, match="found 1"):
        load_queries(broken)
