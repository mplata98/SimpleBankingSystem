"""Tests for banking.bank: the async Bank service for clients and accounts."""

import re
from datetime import datetime
from decimal import Decimal
from typing import override
from uuid import UUID, uuid4

import pytest

from banking.account import Account, AccountStatus
from banking.bank import Bank
from banking.client import ClientStatus
from banking.exceptions import (
    AccountNotFoundError,
    BankingError,
    ClientNotFoundError,
    CurrencyMismatchError,
    InvalidAmountError,
    InvalidClientNameError,
)
from banking.in_memory import InMemoryStorage, InMemoryUnitOfWork
from banking.money import Currency, Money
from banking.repositories import AccountRepository, TransactionRepository
from banking.transaction import SYSTEM_USER_ID, Transaction, TransactionType
from banking.unit_of_work import UnitOfWorkFactory
from helpers import FIXED_TIME, fixed_clock, usd

# Every test builds its data through the `bank` fixture and asserts through Bank's methods, or
# reads the committed storage through `new_uow` (the same storage the `bank` fixture uses).


# Hand-written fakes for the atomicity tests: each makes one storage write fail, a failure the
# real in-memory storage can't produce on demand. They are injected the way production code is
# wired, through Bank's unit-of-work factory. One fake per write, so a Bank that splits the two
# writes into separate units of work is caught whichever write it does first.


class SimulatedCrashError(Exception):
    """Stands in for a storage failure (a lost connection, a full disk)."""


class CrashingLedger:
    """A TransactionRepository whose append() always fails."""

    async def append(self, transaction: Transaction) -> None:
        raise SimulatedCrashError

    async def list_by_account(
        self, account_id: UUID, *, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        return []


class CrashingLedgerUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose ledger fails."""

    # @property stays outermost: @override then marks the getter function. In the other order
    # it would try to mark the property object, which can't hold the marker, so it is lost.
    @property
    @override
    def transactions(self) -> TransactionRepository:  # Protocol type: mypy checks the fake
        return CrashingLedger()


class CrashingAccounts:
    """An AccountRepository whose add() always fails."""

    async def add(self, account: Account) -> None:
        raise SimulatedCrashError

    async def get(self, account_id: UUID) -> Account:
        raise SimulatedCrashError

    async def update(self, account: Account) -> None:
        raise SimulatedCrashError

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        return []


class CrashingAccountsUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose account repository fails."""

    @property
    @override
    def accounts(self) -> AccountRepository:  # Protocol type: mypy checks the fake
        return CrashingAccounts()


async def test_create_client_returns_active_client_with_given_name(bank: Bank) -> None:
    client = await bank.create_client("  Ann Smith ")

    assert client.name == "Ann Smith"
    assert client.status is ClientStatus.ACTIVE


async def test_bank_stores_clients_through_injected_unit_of_work_factory(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await bank.create_client("Ann Smith")

    # Read back without Bank: Bank wrote to the injected storage and keeps no store of its own.
    async with new_uow() as uow:
        stored = await uow.clients.get(client.id)

    assert stored.id == client.id
    assert stored.name == "Ann Smith"


async def test_get_client_returns_created_client(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    loaded = await bank.get_client(client.id)

    # Compare fields: the repository hands out copies, so `loaded is client` is False.
    assert loaded.id == client.id
    assert loaded.name == "Ann Smith"
    assert loaded.status is ClientStatus.ACTIVE


async def test_get_unknown_client_raises_client_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
        await bank.get_client(unknown_id)


async def test_create_client_with_invalid_name_raises_and_stores_nothing(bank: Bank) -> None:
    with pytest.raises(
        InvalidClientNameError, match=re.escape("Invalid client name: must not be empty")
    ):
        await bank.create_client("   ")

    assert await bank.list_clients() == []


async def test_create_client_allows_duplicate_names(bank: Bank) -> None:
    first = await bank.create_client("Ann Smith")
    second = await bank.create_client("Ann Smith")

    clients = await bank.list_clients()

    assert first.id != second.id
    assert [client.id for client in clients] == [first.id, second.id]


async def test_list_clients_returns_all_clients_in_creation_order(bank: Bank) -> None:
    ann = await bank.create_client("Ann Smith")
    bob = await bank.create_client("Bob Jones")
    cara = await bank.create_client("Cara Lee")

    clients = await bank.list_clients()

    assert [client.id for client in clients] == [ann.id, bob.id, cara.id]


async def test_list_clients_without_clients_returns_empty_list(bank: Bank) -> None:
    clients = await bank.list_clients()

    assert clients == []


async def test_changing_a_returned_client_changes_nothing_stored(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    # The domain method on the returned snapshot, not bank.rename_client: nothing is stored.
    client.rename("Ann Jones")

    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Smith"


async def test_open_account_returns_open_account_with_initial_balance(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    account = await bank.open_account(client.id, Currency.USD, usd("100.00"))

    assert account.client_id == client.id
    assert account.currency is Currency.USD
    assert account.balance == usd("100.00")
    assert account.status is AccountStatus.OPEN


async def test_open_account_with_positive_balance_records_opening_deposit(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await bank.create_client("Ann Smith")

    account = await bank.open_account(client.id, Currency.USD, usd("100.00"))

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(account.id)
    assert len(ledger) == 1
    opening = ledger[0]
    assert opening.type is TransactionType.DEPOSIT
    assert opening.amount == usd("100.00")
    assert opening.balance_after == usd("100.00")
    assert opening.account_id == account.id
    assert opening.client_id == client.id
    assert opening.client_name == "Ann Smith"
    assert opening.performed_by == SYSTEM_USER_ID
    assert opening.timestamp == FIXED_TIME  # the injected clock reached the transaction


async def test_open_account_with_zero_balance_records_no_transaction(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await bank.create_client("Ann Smith")

    account = await bank.open_account(client.id, Currency.USD, usd("0.00"))

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(account.id)
    assert ledger == []
    loaded = await bank.get_account(account.id)
    assert loaded.balance == usd("0.00")


async def test_open_account_for_unknown_client_raises_client_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
        await bank.open_account(unknown_id, Currency.USD, usd("100.00"))


@pytest.mark.parametrize(
    ("currency", "initial_balance", "error", "message"),
    [
        (
            Currency.USD,
            usd("-0.01"),
            InvalidAmountError,
            "Invalid amount -0.01 USD: opening balance must not be negative",
        ),
        (
            Currency.EUR,
            usd("100.00"),
            CurrencyMismatchError,
            "Currency mismatch: cannot combine EUR with USD",
        ),
    ],
    ids=["negative", "other-currency"],
)
async def test_open_account_with_invalid_initial_balance_raises_and_stores_nothing(
    bank: Bank,
    currency: Currency,
    initial_balance: Money,
    error: type[BankingError],
    message: str,
) -> None:
    client = await bank.create_client("Ann Smith")

    with pytest.raises(error, match=re.escape(message)):
        await bank.open_account(client.id, currency, initial_balance)

    assert await bank.list_accounts(client.id) == []


async def test_get_account_returns_opened_account(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")
    account = await bank.open_account(client.id, Currency.USD, usd("100.00"))

    loaded = await bank.get_account(account.id)

    assert loaded.id == account.id
    assert loaded.client_id == client.id
    assert loaded.balance == usd("100.00")


async def test_get_unknown_account_raises_account_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await bank.get_account(unknown_id)


async def test_open_account_stores_account_and_opening_deposit_in_one_unit_of_work(
    bank: Bank, storage: InMemoryStorage
) -> None:
    client = await bank.create_client("Ann Smith")
    # The same storage as `bank`, but every ledger write fails.
    crashing_bank = Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.open_account(client.id, Currency.USD, usd("100.00"))

    # The ledger write failed, so the account staged in the same unit of work was discarded.
    assert await bank.list_accounts(client.id) == []


async def test_open_account_stores_no_opening_deposit_when_account_write_fails(
    bank: Bank, storage: InMemoryStorage
) -> None:
    client = await bank.create_client("Ann Smith")
    crashing_bank = Bank(new_uow=lambda: CrashingAccountsUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.open_account(client.id, Currency.USD, usd("100.00"))

    # No account ID exists to query the ledger by, so observe the committed store through its
    # public summary: the client is there, and no account or orphan ledger entry.
    assert repr(storage) == "InMemoryStorage(clients=1, accounts=0, transactions=0)"


async def test_client_can_open_several_accounts_in_same_and_other_currencies(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")
    first_usd = await bank.open_account(client.id, Currency.USD, usd("100.00"))
    second_usd = await bank.open_account(client.id, Currency.USD, usd("0.00"))
    eur = await bank.open_account(client.id, Currency.EUR, Money(Decimal("0.00"), Currency.EUR))

    accounts = await bank.list_accounts(client.id)

    assert [account.id for account in accounts] == [first_usd.id, second_usd.id, eur.id]


async def test_list_accounts_returns_only_that_clients_accounts(bank: Bank) -> None:
    ann = await bank.create_client("Ann Smith")
    bob = await bank.create_client("Bob Jones")
    anns_account = await bank.open_account(ann.id, Currency.USD, usd("100.00"))
    await bank.open_account(bob.id, Currency.USD, usd("100.00"))

    accounts = await bank.list_accounts(ann.id)

    assert [account.id for account in accounts] == [anns_account.id]


async def test_list_accounts_of_client_without_accounts_returns_empty_list(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    accounts = await bank.list_accounts(client.id)

    assert accounts == []


async def test_list_accounts_of_unknown_client_raises_client_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
        await bank.list_accounts(unknown_id)


async def test_rename_client_changes_name(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    renamed = await bank.rename_client(client.id, "Ann Jones")

    assert renamed.id == client.id
    assert renamed.name == "Ann Jones"
    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Jones"


async def test_rename_client_keeps_old_name_in_existing_transactions(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await bank.create_client("Ann Smith")
    account = await bank.open_account(client.id, Currency.USD, usd("100.00"))

    await bank.rename_client(client.id, "Ann Jones")

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(account.id)
    assert [transaction.client_name for transaction in ledger] == ["Ann Smith"]
    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Jones"


async def test_rename_unknown_client_raises_client_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
        await bank.rename_client(unknown_id, "Ann Jones")


async def test_rename_client_with_invalid_name_raises_and_keeps_old_name(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    with pytest.raises(
        InvalidClientNameError, match=re.escape("Invalid client name: must not be empty")
    ):
        await bank.rename_client(client.id, "")

    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Smith"


# A string ID, the realistic mistake (an ID straight from JSON), would otherwise give a
# misleading "not found" for a client that exists: a str never equals a UUID key.


@pytest.mark.parametrize(
    ("method", "parameter"),
    [
        ("get_client", "client_id"),
        ("get_account", "account_id"),
        ("list_accounts", "client_id"),
    ],
)
async def test_lookup_with_string_id_raises_type_error(
    bank: Bank, method: str, parameter: str
) -> None:
    client = await bank.create_client("Ann Smith")

    # getattr returns Any, so mypy accepts the str argument without a type: ignore.
    with pytest.raises(TypeError, match=re.escape(f"{parameter} must be a UUID, not str")):
        await getattr(bank, method)(str(client.id))


async def test_rename_client_with_string_id_raises_type_error(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    with pytest.raises(TypeError, match=re.escape("client_id must be a UUID, not str")):
        await bank.rename_client(str(client.id), "Ann Jones")  # type: ignore[arg-type]  # runtime guard


async def test_open_account_with_string_client_id_raises_type_error(bank: Bank) -> None:
    client = await bank.create_client("Ann Smith")

    with pytest.raises(TypeError, match=re.escape("client_id must be a UUID, not str")):
        await bank.open_account(str(client.id), Currency.USD, usd("100.00"))  # type: ignore[arg-type]  # runtime guard


def test_bank_repr_shows_unit_of_work_factory_and_clock(new_uow: UnitOfWorkFactory) -> None:
    bank = Bank(new_uow=new_uow, clock=fixed_clock)

    # Function reprs contain memory addresses: compare with the same objects' reprs.
    assert repr(bank) == f"Bank(new_uow={new_uow!r}, clock={fixed_clock!r})"
