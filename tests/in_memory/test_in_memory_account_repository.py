"""Tests for banking.in_memory.account_repository, through the AccountRepository Protocol."""

import re
from uuid import uuid4

import pytest

from banking.account import Account, AccountStatus
from banking.client import Client
from banking.exceptions import AccountNotFoundError
from banking.in_memory import InMemoryAccountRepository
from banking.money import Currency
from banking.transaction import SYSTEM_USER_ID
from banking.unit_of_work import UnitOfWorkFactory
from helpers import fixed_clock, usd


async def test_added_account_can_be_read_after_commit(
    new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.accounts.add(account)

    async with new_uow() as uow:
        loaded = await uow.accounts.get(account.id)

    assert loaded.id == account.id
    assert loaded.client_id == client.id
    assert loaded.currency is Currency.USD
    assert loaded.balance == usd("100.00")
    assert loaded.status is AccountStatus.OPEN


async def test_get_unknown_account_raises_account_not_found(new_uow: UnitOfWorkFactory) -> None:
    unknown_id = uuid4()

    async with new_uow() as uow:
        with pytest.raises(
            AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")
        ):
            await uow.accounts.get(unknown_id)


async def test_list_by_client_returns_only_that_clients_accounts(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    other_client = Client("Bob Jones")
    first_usd = Account(client.id, Currency.USD)
    others = Account(other_client.id, Currency.USD)
    second_usd = Account(client.id, Currency.USD)
    eur = Account(client.id, Currency.EUR)
    async with new_uow() as uow:
        await uow.accounts.add(first_usd)
        await uow.accounts.add(others)
        await uow.accounts.add(second_usd)
        await uow.accounts.add(eur)

    async with new_uow() as uow:
        accounts = await uow.accounts.list_by_client(client.id)

    assert [loaded.id for loaded in accounts] == [first_usd.id, second_usd.id, eur.id]


async def test_list_by_client_without_accounts_returns_empty_list(
    new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.accounts.add(Account(uuid4(), Currency.USD))

    async with new_uow() as uow:
        accounts = await uow.accounts.list_by_client(client.id)

    assert accounts == []


async def test_add_existing_account_raises_value_error(
    new_uow: UnitOfWorkFactory, account: Account
) -> None:
    async with new_uow() as uow:
        await uow.accounts.add(account)

    async with new_uow() as uow:
        with pytest.raises(ValueError, match=re.escape(f"Account {account.id} already exists")):
            await uow.accounts.add(account)


async def test_update_persists_new_balance(
    new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.accounts.add(account)
    async with new_uow() as uow:
        loaded = await uow.accounts.get(account.id)
        loaded.deposit(usd("30.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)
        await uow.accounts.update(loaded)

    async with new_uow() as uow:
        reloaded = await uow.accounts.get(account.id)

    assert reloaded.balance == usd("130.00")


async def test_update_unknown_account_raises_account_not_found(
    new_uow: UnitOfWorkFactory, account: Account
) -> None:
    async with new_uow() as uow:
        with pytest.raises(
            AccountNotFoundError, match=re.escape(f"Account {account.id} not found")
        ):
            await uow.accounts.update(account)


async def test_changing_a_loaded_account_without_update_changes_nothing(
    new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.accounts.add(account)
    async with new_uow() as uow:
        loaded = await uow.accounts.get(account.id)
        # no update(): the deposit stays on this copy
        loaded.deposit(usd("30.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)

    async with new_uow() as uow:
        reloaded = await uow.accounts.get(account.id)

    assert reloaded.balance == usd("100.00")


async def test_changing_an_account_after_add_changes_nothing(
    new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.accounts.add(account)
        # the repository stored a copy, not this object
        account.deposit(usd("30.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)

    async with new_uow() as uow:
        loaded = await uow.accounts.get(account.id)

    assert loaded.balance == usd("100.00")


async def test_changing_an_account_after_update_changes_nothing(
    new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    async with new_uow() as uow:
        await uow.accounts.add(account)
    async with new_uow() as uow:
        loaded = await uow.accounts.get(account.id)
        loaded.deposit(usd("30.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)
        await uow.accounts.update(loaded)
        # after update(): the repository keeps its own copy
        loaded.deposit(usd("30.00"), client=client, performed_by=SYSTEM_USER_ID, clock=fixed_clock)

    async with new_uow() as uow:
        reloaded = await uow.accounts.get(account.id)

    assert reloaded.balance == usd("130.00")


@pytest.mark.parametrize("value", [None, "USD", uuid4()], ids=["none", "str", "uuid"])
async def test_add_non_account_raises_type_error(new_uow: UnitOfWorkFactory, value: object) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("account must be an Account, not ")):
            await uow.accounts.add(value)  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize("value", [None, "USD", uuid4()], ids=["none", "str", "uuid"])
async def test_update_non_account_raises_type_error(
    new_uow: UnitOfWorkFactory, value: object
) -> None:
    async with new_uow() as uow:
        with pytest.raises(TypeError, match=re.escape("account must be an Account, not ")):
            await uow.accounts.update(value)  # type: ignore[arg-type]  # runtime guard


def test_account_repository_repr_shows_counts(account: Account, client: Client) -> None:
    eur = Account(client.id, Currency.EUR)
    repository = InMemoryAccountRepository(committed={account.id: account}, staged={eur.id: eur})

    assert repr(repository) == "InMemoryAccountRepository(accounts=2, staged=1)"
