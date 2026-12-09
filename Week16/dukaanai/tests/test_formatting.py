"""Lakh-style money formatting (app/formatting.py)."""

from decimal import Decimal

import pytest

from app.formatting import group, rs, short


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0"),
        (999, "999"),
        (1000, "1,000"),
        (99_999, "99,999"),
        (100_000, "1,00,000"),
        (1_317_490, "13,17,490"),
        (31_397_450, "3,13,97,450"),
        (-68_997, "-68,997"),
        (6217.5, "6,218"),  # whole rupees, half rounds up
        (Decimal("3748.00"), "3,748"),
    ],
)
def test_group(value, expected):
    assert group(value) == expected


def test_rs():
    assert rs(1_317_490) == "Rs 13,17,490"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (62_170, "Rs 62,170"),  # under 1 lakh: the full amount
        (100_000, "Rs 1 lakh"),
        (3_139_745, "Rs 31.4 lakh"),
        (3_100_000, "Rs 31 lakh"),
        (25_000_000, "Rs 2.5 crore"),
        (-250_000, "Rs -2.5 lakh"),
    ],
)
def test_short(value, expected):
    assert short(value) == expected
