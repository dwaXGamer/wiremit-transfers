from decimal import Decimal

import pytest

from app.fees import calculate_fee


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        # the five cases from the brief
        ("10.00", "2.00"),
        ("50.00", "2.00"),
        ("66.67", "2.00"),  # 3% is 2.0001, which rounds to 2.00
        ("100.00", "3.00"),
        ("1000.00", "30.00"),
        # my own edge cases
        ("66.66", "2.00"),  # 3% is 1.9998, just under the minimum
        ("66.84", "2.01"),  # first amount where 3% beats the minimum after rounding
        ("101.50", "3.05"),  # 3.045: half up gives 3.05, banker's rounding would give 3.04
        ("250.50", "7.52"),  # 7.515 rounds half up to 7.52
        ("999.99", "30.00"),  # 29.9997 rounds to 30.00
    ],
)
def test_calculate_fee(amount, expected):
    assert calculate_fee(Decimal(amount)) == Decimal(expected)


def test_fee_always_has_two_decimal_places():
    assert calculate_fee(Decimal("100")).as_tuple().exponent == -2


def test_float_is_rejected():
    with pytest.raises(TypeError):
        calculate_fee(100.0)
