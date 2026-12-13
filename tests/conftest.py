"""Fixtures shared by several test files. pytest discovers this module automatically.

The API fixtures live here too, not in ``tests/api/conftest.py``: test folders have no
``__init__.py``, so mypy would see two top-level modules named ``conftest`` and stop.
"""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI

from banking.account import Account
from banking.api.dependencies import get_bank
from banking.api.main import create_app
from banking.bank import Bank
from banking.client import Client
from banking.in_memory import InMemoryStorage, InMemoryUnitOfWork
from banking.money import Currency
from banking.transaction import SYSTEM_USER_ID
from banking.unit_of_work import UnitOfWorkFactory
from helpers import fixed_clock, usd


@pytest.fixture
def client() -> Client:
    return Client("Ann Smith")


@pytest.fixture
def account(client: Client) -> Account:
    """An open USD account of ``client`` holding 100.00 USD (not stored anywhere yet)."""
    account, _ = Account.open(
        client, Currency.USD, usd("100.00"), performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )
    return account


@pytest.fixture
def storage() -> InMemoryStorage:
    """Empty committed storage: what a fresh database would hold."""
    return InMemoryStorage()


@pytest.fixture
def new_uow(storage: InMemoryStorage) -> UnitOfWorkFactory:
    """Creates units of work over ``storage``, the way Bank receives them.

    Typed with the Protocol alias, so tests talk to the interfaces and mypy checks that
    InMemoryUnitOfWork satisfies UnitOfWork. A future database adapter could parametrize this
    fixture to run the same tests against it.
    """
    return lambda: InMemoryUnitOfWork(storage)


@pytest.fixture
def bank(new_uow: UnitOfWorkFactory) -> Bank:
    """A Bank over the test's ``storage``, with a fixed clock.

    A sync fixture: building a Bank awaits nothing, and async tests can use it all the same.
    """
    return Bank(new_uow=new_uow, clock=fixed_clock)


# Stored accounts: the `opened_` prefix means "opened through ``bank``", unlike the unstored
# `account` above (and `other_account` in test_account.py and test_statement.py).


@pytest.fixture
async def opened_account(bank: Bank) -> Account:
    """Ann Smith's USD account, opened through ``bank`` with 100.00 USD."""
    client = await bank.create_client("Ann Smith")
    return await bank.open_account(client.id, Currency.USD, usd("100.00"))


@pytest.fixture
async def opened_other_account(bank: Bank) -> Account:
    """Ben Jones's USD account, opened through ``bank`` with 100.00 USD."""
    client = await bank.create_client("Ben Jones")
    return await bank.open_account(client.id, Currency.USD, usd("100.00"))


@pytest.fixture
def app(bank: Bank) -> FastAPI:
    """A fresh app whose routes use the test's ``bank`` (fixed clock, empty storage)."""
    app = create_app()
    app.dependency_overrides[get_bank] = lambda: bank
    return app


@pytest.fixture
async def api(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client that calls ``app`` in-process (no server, no network, no lifespan)."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
