"""Plain helpers shared by several test files: ``from helpers import usd``.

Fixtures live in ``conftest.py``; these are ordinary functions and constants, because ``usd()``
is also called inside ``@pytest.mark.parametrize`` lists, where fixtures are not available.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Final

from banking.money import Currency, Money

FIXED_TIME: Final = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)
"""The time every ``fixed_clock`` call returns."""


def fixed_clock() -> datetime:
    """A clock that always returns FIXED_TIME, so tests never depend on the real time."""
    return FIXED_TIME


def usd(amount: str) -> Money:
    """Build a USD Money through the constructor (not parse), to keep tests short."""
    return Money(Decimal(amount), Currency.USD)
