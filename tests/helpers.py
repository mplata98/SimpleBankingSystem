"""Plain helpers shared by several test files: ``from helpers import usd``.

Fixtures live in ``conftest.py``; these are ordinary functions and constants, because ``usd()``
is also called inside ``@pytest.mark.parametrize`` lists, where fixtures are not available.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Final
from uuid import UUID

import httpx

from banking.account import AccountStatus
from banking.api.errors import PROBLEM_JSON, PROBLEM_TYPE_PREFIX
from banking.money import Currency, Money
from banking.unit_of_work import UnitOfWorkFactory

FIXED_TIME: Final = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)
"""The time every ``fixed_clock`` call returns."""

UNKNOWN_ID: Final = UUID("00000000-0000-4000-8000-000000000000")
"""A well-formed ID that no test stores, for "not found" cases."""


def fixed_clock() -> datetime:
    """A clock that always returns FIXED_TIME, so tests never depend on the real time."""
    return FIXED_TIME


def usd(amount: str) -> Money:
    """Build a USD Money through the constructor (not parse), to keep tests short."""
    return Money(Decimal(amount), Currency.USD)


def assert_problem(response: httpx.Response, *, status: int, code: str) -> None:
    """Assert that ``response`` is an RFC 9457 problem with this status and code."""
    assert response.status_code == status
    # Exact match: Starlette adds "; charset=utf-8" only to text/* media types.
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["status"] == status
    assert body["code"] == code
    assert body["type"] == f"{PROBLEM_TYPE_PREFIX}{code}"
    assert body["title"]
    assert body["detail"]


async def close_in_storage(new_uow: UnitOfWorkFactory, account_id: UUID) -> None:
    """Close the stored account directly: status is a plain attribute until CR 14 adds close()."""
    async with new_uow() as uow:
        stored = await uow.accounts.get(account_id)
        stored.status = AccountStatus.CLOSED
        await uow.accounts.update(stored)
