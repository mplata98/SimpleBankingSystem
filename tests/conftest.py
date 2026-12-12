"""Fixtures shared by several test files. pytest discovers this module automatically."""

import pytest

from banking.account import Account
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
    return Account.open(
        client, Currency.USD, usd("100.00"), performed_by=SYSTEM_USER_ID, clock=fixed_clock
    )[0]


@pytest.fixture
def storage() -> InMemoryStorage:
    """Empty committed storage: what a fresh database would hold."""
    return InMemoryStorage()


@pytest.fixture
def new_uow(storage: InMemoryStorage) -> UnitOfWorkFactory:
    """Creates units of work over ``storage``, the way Bank (CR 05) will receive them.

    Typed with the Protocol alias, so tests talk to the interfaces and mypy checks that
    InMemoryUnitOfWork satisfies UnitOfWork. A future database adapter could parametrize this
    fixture to run the same tests against it.
    """
    return lambda: InMemoryUnitOfWork(storage)
