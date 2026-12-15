"""Contract tests for every AccountRepository (banking.repositories), on every backend.

Runs once per storage backend through the ``backend_uow`` fixture (tests/conftest.py): a test
that passes on all of them is a statement about the Protocol, not about one implementation.
Each test arranges in one ``async with backend_uow()`` block and asserts by reading in a fresh
one, so it checks what was committed, not what one unit of work happens to hold.
"""

import re
from decimal import Decimal
from uuid import uuid4

import pytest

from banking.account import Account, AccountStatus
from banking.client import Client
from banking.exceptions import AccountNotFoundError
from banking.money import Currency, Money
from banking.unit_of_work import UnitOfWorkFactory
from helpers import TEST_USER_ID, fixed_clock, usd


async def test_added_account_can_be_read_after_commit(
    backend_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.accounts.add(account)

    async with backend_uow() as uow:
        loaded = await uow.accounts.get(account.id)

    assert loaded.id == account.id
    assert loaded.client_id == client.id
    assert loaded.currency is Currency.USD
    assert loaded.balance == usd("100.00")
    assert loaded.status is AccountStatus.OPEN


async def test_get_unknown_account_raises_account_not_found(backend_uow: UnitOfWorkFactory) -> None:
    unknown_id = uuid4()

    async with backend_uow() as uow:
        with pytest.raises(
            AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")
        ):
            await uow.accounts.get(unknown_id)


async def test_list_by_client_returns_only_that_clients_accounts(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    other_client = Client("Bob Jones")
    first_usd = Account(client.id, Currency.USD)
    others = Account(other_client.id, Currency.USD)
    second_usd = Account(client.id, Currency.USD)
    eur = Account(client.id, Currency.EUR)
    async with backend_uow() as uow:
        await uow.accounts.add(first_usd)
        await uow.accounts.add(others)
        await uow.accounts.add(second_usd)
        await uow.accounts.add(eur)

    async with backend_uow() as uow:
        accounts = await uow.accounts.list_by_client(client.id)

    assert [loaded.id for loaded in accounts] == [first_usd.id, second_usd.id, eur.id]


async def test_list_by_client_without_accounts_returns_empty_list(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.accounts.add(Account(uuid4(), Currency.USD))

    async with backend_uow() as uow:
        accounts = await uow.accounts.list_by_client(client.id)

    assert accounts == []


async def test_add_existing_account_raises_value_error(
    backend_uow: UnitOfWorkFactory, account: Account
) -> None:
    async with backend_uow() as uow:
        await uow.accounts.add(account)

    async with backend_uow() as uow:
        with pytest.raises(ValueError, match=re.escape(f"Account {account.id} already exists")):
            await uow.accounts.add(account)


async def test_update_persists_new_balance(
    backend_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.accounts.add(account)
    async with backend_uow() as uow:
        loaded = await uow.accounts.get(account.id)
        loaded.deposit(usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)
        await uow.accounts.update(loaded)

    async with backend_uow() as uow:
        reloaded = await uow.accounts.get(account.id)

    assert reloaded.balance == usd("130.00")


async def test_update_unknown_account_raises_account_not_found(
    backend_uow: UnitOfWorkFactory, account: Account
) -> None:
    async with backend_uow() as uow:
        with pytest.raises(
            AccountNotFoundError, match=re.escape(f"Account {account.id} not found")
        ):
            await uow.accounts.update(account)


async def test_changing_a_loaded_account_without_update_changes_nothing(
    backend_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.accounts.add(account)
    async with backend_uow() as uow:
        loaded = await uow.accounts.get(account.id)
        # no update(): the deposit stays on this copy
        loaded.deposit(usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    async with backend_uow() as uow:
        reloaded = await uow.accounts.get(account.id)

    assert reloaded.balance == usd("100.00")


async def test_changing_an_account_after_add_changes_nothing(
    backend_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.accounts.add(account)
        # the repository stored a copy, not this object
        account.deposit(usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    async with backend_uow() as uow:
        loaded = await uow.accounts.get(account.id)

    assert loaded.balance == usd("100.00")


async def test_changing_an_account_after_update_changes_nothing(
    backend_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with backend_uow() as uow:
        await uow.accounts.add(account)
    async with backend_uow() as uow:
        loaded = await uow.accounts.get(account.id)
        loaded.deposit(usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)
        await uow.accounts.update(loaded)
        # after update(): the repository keeps its own copy
        loaded.deposit(usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)

    async with backend_uow() as uow:
        reloaded = await uow.accounts.get(account.id)

    assert reloaded.balance == usd("130.00")


@pytest.mark.parametrize("value", [None, "USD", uuid4()], ids=["none", "str", "uuid"])
async def test_add_non_account_raises_type_error(
    backend_uow: UnitOfWorkFactory, value: object
) -> None:
    async with backend_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("account must be an Account, not ")):
            await uow.accounts.add(value)  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize("value", [None, "USD", uuid4()], ids=["none", "str", "uuid"])
async def test_update_non_account_raises_type_error(
    backend_uow: UnitOfWorkFactory, value: object
) -> None:
    async with backend_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("account must be an Account, not ")):
            await uow.accounts.update(value)  # type: ignore[arg-type]  # runtime guard


# Round trips (CR 16): every state an account can reach must come back exactly as stored.


async def test_closed_account_round_trips_status_and_zero_balance(
    backend_uow: UnitOfWorkFactory, client: Client
) -> None:
    closed = Account(client.id, Currency.EUR)
    closed.close()
    async with backend_uow() as uow:
        await uow.accounts.add(closed)

    async with backend_uow() as uow:
        loaded = await uow.accounts.get(closed.id)

    assert loaded.status is AccountStatus.CLOSED
    assert loaded.balance == Money(Decimal("0"), Currency.EUR)


@pytest.mark.parametrize(
    "amount", ["0", "0.01", "10.5", "999999999999999.99", "1E+2"], ids=lambda amount: amount
)
async def test_money_round_trips_with_its_exponent(
    backend_uow: UnitOfWorkFactory, client: Client, amount: str
) -> None:
    # Equal is not enough: Decimal("10.5") == Decimal("10.50"), but the API prints the exponent.
    stored = Account.restore(
        id=uuid4(),
        client_id=client.id,
        currency=Currency.USD,
        balance=usd(amount),
        status=AccountStatus.OPEN,
    )
    async with backend_uow() as uow:
        await uow.accounts.add(stored)

    async with backend_uow() as uow:
        loaded = await uow.accounts.get(stored.id)

    assert str(loaded.balance.amount) == amount
