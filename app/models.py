"""Request and response shapes. Pydantic checks every request against these."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

# Ids are BIGINT in the database, so anything larger can never exist.
MAX_BIGINT = 9_223_372_036_854_775_807


class Status(StrEnum):
    PENDING = "PENDING"
    PAID = "PAID"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


# strict=True: "1", 1.0 and true are refused, only a real whole number is accepted
EntityId = Annotated[int, Field(strict=True, gt=0, le=MAX_BIGINT)]

# Money: between 10 and 1000 inclusive, at most 2 decimal places.
# Accepts 100, 100.5 or "100.50". Returned as a string ("103.00") so it stays exact.
Amount = Annotated[Decimal, Field(ge=10, le=1000, decimal_places=2, allow_inf_nan=False)]


class CamelModel(BaseModel):
    # Python uses customer_id, the JSON uses customerId (as in the brief)
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class TransferCreate(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid")

    customer_id: EntityId
    recipient_id: EntityId
    amount: Amount


class Quote(CamelModel):
    amount: Decimal
    fee: Decimal
    total: Decimal


class Customer(CamelModel):
    # No email: the list is public in this first version, so it shares names only.
    id: int
    full_name: str


class Recipient(CamelModel):
    id: int
    customer_id: int
    full_name: str


class Transfer(CamelModel):
    id: int
    customer_id: int
    recipient_id: int
    amount: Decimal
    fee: Decimal
    total: Decimal
    status: Status
    created_at: datetime


# ---------------------------------------------------------------- reports (queries.sql)


class PendingReportRow(CamelModel):
    id: int
    customer: str
    recipient: str
    amount: Decimal
    fee: Decimal
    total: Decimal
    created_at: datetime


class MonthlyTotalRow(CamelModel):
    id: int
    full_name: str
    total_amount: Decimal
    total_fees: Decimal


class NeverSentRow(CamelModel):
    # Query (c) also returns the email. It is left out here on purpose:
    # the web page has no login yet, so it shares names only.
    id: int
    full_name: str


class Reports(CamelModel):
    pending_over_one_hour: list[PendingReportRow]
    monthly_totals: list[MonthlyTotalRow]
    never_sent: list[NeverSentRow]
