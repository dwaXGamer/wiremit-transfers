"""Transfer fee: 3% of the amount, minimum USD 2.00, in whole cents.

Bugs fixed from the original version:
1. `amount * 0.3` charged 30%, not 3%.
2. `fee == 2` compared instead of assigning, so the minimum never applied.
3. `round(fee)` rounded to whole dollars, so 3.45 became 3.
4. Floats cannot hold most cent values exactly (0.1 + 0.2 != 0.3), and Python's
   round() uses banker's rounding. Money now uses Decimal with ROUND_HALF_UP.
"""

from decimal import ROUND_HALF_UP, Decimal

FEE_RATE = Decimal("0.03")
MINIMUM_FEE = Decimal("2.00")
CENT = Decimal("0.01")


def calculate_fee(amount: Decimal) -> Decimal:
    """Return the fee for a transfer amount, rounded half up to the cent."""
    if not isinstance(amount, Decimal):
        # Refuse floats outright, so one can never slip into a money calculation.
        raise TypeError("amount must be a Decimal")

    fee = (amount * FEE_RATE).quantize(CENT, rounding=ROUND_HALF_UP)
    return max(fee, MINIMUM_FEE)
