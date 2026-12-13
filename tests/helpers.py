"""Plain helpers shared by several test files: ``from helpers import usd``.

Fixtures live in ``conftest.py``; these are ordinary functions and constants, because ``usd()``
is also called inside ``@pytest.mark.parametrize`` lists, where fixtures are not available.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Final
from uuid import UUID, uuid4

import httpx

from banking.account import AccountStatus
from banking.api.errors import PROBLEM_JSON, PROBLEM_TYPE_PREFIX
from banking.api.security import create_access_token, hash_password
from banking.api.settings import Settings
from banking.bank import Bank
from banking.client import Client
from banking.money import Currency, Money
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import User

FIXED_TIME: Final = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)
"""The time every ``fixed_clock`` call returns."""

UNKNOWN_ID: Final = UUID("00000000-0000-4000-8000-000000000000")
"""A well-formed ID that no test stores, for "not found" cases."""

TEST_USER_ID: Final = UUID("00000000-0000-4000-8000-0000000000aa")
"""Some user's ID, for domain and storage tests that record ``performed_by`` but need no User."""

# Placeholders, never real secrets: low entropy on purpose, so the gitleaks scan stays quiet.

TEST_SECRET_KEY: Final = "test-secret-key-" + "0" * 48
"""The JWT signing key of the test settings: 64 characters, enough for any HMAC algorithm."""

TEST_PASSWORD: Final = "test-password-0000"
"""The password of every stored test user (18 characters: the minimum is 15)."""

# One real Argon2 hash, computed once when this module is imported (about 33 ms per run). With a
# fake hash, logging in as a test user would raise UnknownHashError: a 500 that looks like a
# production bug. Import-time work is fine here, unlike in banking.api.security: only the test
# run imports helpers, and a constant (unlike a fixture) can be used in parametrize lists.
TEST_PASSWORD_HASH: Final = hash_password(TEST_PASSWORD)
"""The password hash of every stored test user: any of them can log in with TEST_PASSWORD."""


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


async def add_client(bank: Bank, name: str, *, username: str | None = None) -> Client:
    """Create a client with a customer login whose password is TEST_PASSWORD.

    Without a username, a unique one is made up: most tests only need *a* client.
    """
    return await bank.create_client(
        name,
        username=username or f"user.{uuid4().hex[:12]}",
        password_hash=TEST_PASSWORD_HASH,
    )


def bearer(user: User, settings: Settings) -> dict[str, str]:
    """The Authorization header of a fresh access token for ``user``.

    The token is minted directly, not through POST /auth/token: no Argon2 verify per test.
    It uses the real time, because PyJWT checks exp against it.
    """
    token = create_access_token(
        user.id,
        secret_key=settings.jwt_secret_key.get_secret_value(),
        lifetime=settings.access_token_lifetime,
        now=datetime.now(UTC),
    )
    return {"Authorization": f"Bearer {token}"}
