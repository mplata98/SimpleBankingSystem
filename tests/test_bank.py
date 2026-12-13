"""Tests for banking.bank: the async Bank service for clients, accounts and their money."""

import asyncio
import itertools
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from types import TracebackType
from typing import Final, override
from uuid import UUID, uuid4

import pytest

from banking.account import Account, AccountStatus
from banking.bank import Bank
from banking.client import ClientStatus
from banking.exceptions import (
    AccountClosedError,
    AccountNotFoundError,
    BankingError,
    ClientNotFoundError,
    CurrencyMismatchError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidClientNameError,
    InvalidTransferTitleError,
    SameAccountTransferError,
)
from banking.in_memory import InMemoryStorage, InMemoryUnitOfWork
from banking.money import Currency, Money
from banking.repositories import AccountRepository, TransactionRepository
from banking.transaction import (
    MAX_TITLE_LENGTH,
    SYSTEM_USER_ID,
    Clock,
    Transaction,
    TransactionType,
)
from banking.unit_of_work import UnitOfWorkFactory
from helpers import FIXED_TIME, close_in_storage, fixed_clock, usd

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


class CrashingAccountUpdates:
    """An AccountRepository that reads normally but whose update() always fails."""

    def __init__(self, inner: AccountRepository) -> None:
        self._inner: Final = inner

    async def add(self, account: Account) -> None:
        await self._inner.add(account)

    async def get(self, account_id: UUID) -> Account:
        return await self._inner.get(account_id)

    async def update(self, account: Account) -> None:
        raise SimulatedCrashError

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        return await self._inner.list_by_client(client_id)


class CrashingAccountUpdatesUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose account updates fail (reads still work)."""

    @property
    @override
    def accounts(self) -> AccountRepository:  # Protocol type: mypy checks the fake
        # super().accounts runs the parent's getter: the real staged-plus-committed view.
        return CrashingAccountUpdates(super().accounts)


# For transfers (CR 07): fail the N-th write of the whole operation, for N = 1 to 4. The counter
# is shared by every unit of work the factory makes, so "write 3 fails" means write 3 of the
# operation even if a (wrong) Bank split it over two units of work: the test then fails because
# half the transfer was stored, not through a confusing DID NOT RAISE.


class WriteCounter:
    """Counts storage writes across units of work and fails the ``fail_at``-th one."""

    def __init__(self, fail_at: int) -> None:
        self._fail_at: Final = fail_at
        self._count = 0

    def tick(self) -> None:
        self._count += 1
        if self._count == self._fail_at:
            raise SimulatedCrashError


class CountingAccounts:
    """An AccountRepository that counts add() and update() with a WriteCounter."""

    def __init__(self, inner: AccountRepository, writes: WriteCounter) -> None:
        self._inner: Final = inner
        self._writes: Final = writes

    async def add(self, account: Account) -> None:
        self._writes.tick()
        await self._inner.add(account)

    async def get(self, account_id: UUID) -> Account:
        return await self._inner.get(account_id)

    async def update(self, account: Account) -> None:
        self._writes.tick()
        await self._inner.update(account)

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        return await self._inner.list_by_client(client_id)


class CountingLedger:
    """A TransactionRepository that counts append() with a WriteCounter."""

    def __init__(self, inner: TransactionRepository, writes: WriteCounter) -> None:
        self._inner: Final = inner
        self._writes: Final = writes

    async def append(self, transaction: Transaction) -> None:
        self._writes.tick()
        await self._inner.append(transaction)

    async def list_by_account(
        self, account_id: UUID, *, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        return await self._inner.list_by_account(account_id, start=start, end=end)


class CountingUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose account and ledger writes go through a shared WriteCounter."""

    def __init__(self, storage: InMemoryStorage, *, writes: WriteCounter) -> None:
        super().__init__(storage)
        self._writes: Final = writes

    @property
    @override
    def accounts(self) -> AccountRepository:  # Protocol type: mypy checks the fake
        return CountingAccounts(super().accounts, self._writes)

    @property
    @override
    def transactions(self) -> TransactionRepository:
        return CountingLedger(super().transactions, self._writes)


# Fakes for the concurrency tests. The in-memory repositories are `async def` but never
# suspend, so without a fake every Bank operation runs to the end in one go and no race can
# happen. Each fake pauses where a database round trip would: just before the commit.


class YieldingUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork that gives other tasks a turn before committing.

    The in-memory repositories never suspend, so without this every Bank operation runs to the
    end in one go and no race can happen. A database round trip would pause here.
    """

    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        # No try/finally on purpose: in a `finally`, exc_type would still be None, so a
        # cancelled operation would commit. Cancelled here, the staged changes are dropped.
        await asyncio.sleep(0)  # a yield point, not a delay: lets every other ready task run
        await super().__aexit__(exc_type, exc, traceback)


@pytest.fixture
def racing_bank(storage: InMemoryStorage) -> Bank:
    """A Bank over the test's ``storage`` whose units of work pause before committing."""
    return Bank(new_uow=lambda: YieldingUnitOfWork(storage), clock=fixed_clock)


class GatedUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork that pauses before committing until the test releases it."""

    def __init__(
        self, storage: InMemoryStorage, *, reached: asyncio.Event, release: asyncio.Event
    ) -> None:
        super().__init__(storage)
        self._reached: Final = reached
        self._release: Final = release

    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._reached.set()  # tell the test: paused, holding the account's lock
        await self._release.wait()
        await super().__aexit__(exc_type, exc, traceback)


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


# Deposits and withdrawals (CR 06). Most tests start from `opened_account` (conftest): 100.00 USD.


async def test_deposit_returns_transaction_and_increases_balance(
    bank: Bank, opened_account: Account
) -> None:
    user_id = uuid4()  # not SYSTEM_USER_ID: proves performed_by is passed through

    transaction = await bank.deposit(opened_account.id, usd("50.00"), performed_by=user_id)

    assert transaction.type is TransactionType.DEPOSIT
    assert transaction.amount == usd("50.00")
    assert transaction.balance_after == usd("150.00")
    assert transaction.account_id == opened_account.id
    assert transaction.client_id == opened_account.client_id
    assert transaction.client_name == "Ann Smith"
    assert transaction.performed_by == user_id
    assert transaction.timestamp == FIXED_TIME  # the Bank's clock reached the transaction
    assert (await bank.get_account(opened_account.id)).balance == usd("150.00")


async def test_deposit_records_clients_current_name(bank: Bank, opened_account: Account) -> None:
    await bank.rename_client(opened_account.client_id, "Ann Jones")

    transaction = await bank.deposit(opened_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID)

    # The owner is loaded for every operation, so the snapshot is the name at deposit time.
    assert transaction.client_name == "Ann Jones"


async def test_withdraw_returns_transaction_and_decreases_balance(
    bank: Bank, opened_account: Account
) -> None:
    user_id = uuid4()

    transaction = await bank.withdraw(opened_account.id, usd("30.00"), performed_by=user_id)

    assert transaction.type is TransactionType.WITHDRAWAL
    assert transaction.amount == usd("30.00")
    assert transaction.balance_after == usd("70.00")
    assert transaction.account_id == opened_account.id
    assert transaction.client_id == opened_account.client_id
    assert transaction.client_name == "Ann Smith"
    assert transaction.performed_by == user_id
    assert transaction.timestamp == FIXED_TIME
    assert (await bank.get_account(opened_account.id)).balance == usd("70.00")


async def test_withdraw_entire_balance_leaves_zero(bank: Bank, opened_account: Account) -> None:
    await bank.withdraw(opened_account.id, usd("100.00"), performed_by=SYSTEM_USER_ID)

    assert (await bank.get_account(opened_account.id)).balance == usd("0.00")


# Runs a test for both operations by passing the unbound methods, called as
# operation(bank, ...): the async twin of OPERATIONS in test_account.py.
OPERATIONS = pytest.mark.parametrize(
    "operation", [Bank.deposit, Bank.withdraw], ids=["deposit", "withdraw"]
)


@OPERATIONS
async def test_operation_appends_returned_transaction_to_ledger(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
) -> None:
    transaction = await operation(
        bank, opened_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID
    )

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 2  # the opening deposit, then this one
    assert ledger[-1] == transaction  # a frozen dataclass: compared by value


@pytest.mark.parametrize(
    ("operation", "money", "error", "message"),
    [
        (
            Bank.deposit,
            usd("0.00"),
            InvalidAmountError,
            "Invalid amount 0.00 USD: must be positive",
        ),
        (
            Bank.withdraw,
            usd("-5.00"),
            InvalidAmountError,
            "Invalid amount -5.00 USD: must be positive",
        ),
        (
            Bank.deposit,
            usd("999999999999999.99"),
            InvalidAmountError,
            "Invalid amount 1000000000000099.99: exceeds the maximum of 999999999999999.99",
        ),
        (
            Bank.deposit,
            Money(Decimal("10.00"), Currency.EUR),
            CurrencyMismatchError,
            "Currency mismatch: cannot combine USD with EUR",
        ),
        (
            Bank.withdraw,
            Money(Decimal("10.00"), Currency.EUR),
            CurrencyMismatchError,
            "Currency mismatch: cannot combine USD with EUR",
        ),
        (
            Bank.withdraw,
            usd("100.01"),
            InsufficientFundsError,
            "Insufficient funds: requested 100.01 USD, balance is 100.00 USD",
        ),
    ],
    ids=[
        "deposit-zero",
        "withdraw-negative",
        "deposit-above-maximum",
        "deposit-other-currency",
        "withdraw-other-currency",
        "withdraw-more-than-balance",
    ],
)
async def test_operation_with_invalid_money_raises_and_stores_nothing(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
    money: Money,
    error: type[BankingError],
    message: str,
) -> None:
    # The full message: Bank neither wraps nor rewords the domain error.
    with pytest.raises(error, match=re.escape(message)):
        await operation(bank, opened_account.id, money, performed_by=SYSTEM_USER_ID)

    assert (await bank.get_account(opened_account.id)).balance == usd("100.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1  # only the opening deposit


@OPERATIONS
async def test_operation_on_closed_account_raises_and_stores_nothing(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
) -> None:
    await close_in_storage(new_uow, opened_account.id)

    with pytest.raises(
        AccountClosedError, match=re.escape(f"Account {opened_account.id} is closed")
    ):
        await operation(bank, opened_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID)

    assert (await bank.get_account(opened_account.id)).balance == usd("100.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1


@OPERATIONS
async def test_operation_on_unknown_account_raises_account_not_found(
    bank: Bank, operation: Callable[..., Awaitable[Transaction]]
) -> None:
    unknown_id = uuid4()

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await operation(bank, unknown_id, usd("10.00"), performed_by=SYSTEM_USER_ID)


# Each call gets (bank, known account ID, unknown account ID) and uses the unknown one somewhere.
type _AccountCall = Callable[[Bank, UUID, UUID], Awaitable[Transaction]]


@pytest.mark.parametrize(
    "call",
    [
        lambda bank, _, unknown: bank.deposit(unknown, usd("10.00"), performed_by=SYSTEM_USER_ID),
        lambda bank, _, unknown: bank.withdraw(unknown, usd("10.00"), performed_by=SYSTEM_USER_ID),
        lambda bank, known, unknown: bank.transfer(
            unknown, known, usd("10.00"), performed_by=SYSTEM_USER_ID
        ),
        lambda bank, known, unknown: bank.transfer(
            known, unknown, usd("10.00"), performed_by=SYSTEM_USER_ID
        ),
    ],
    ids=["deposit", "withdraw", "transfer-from-unknown", "transfer-to-unknown"],
)
async def test_operation_on_unknown_account_leaves_no_lock_behind(
    bank: Bank, opened_account: Account, call: _AccountCall
) -> None:
    with pytest.raises(AccountNotFoundError):
        await call(bank, opened_account.id, uuid4())

    # White-box on purpose: the lock registry has no public view, and adding one only for this
    # test would be API for tests (the same stated exception as repr(storage) in CR 05). Locks
    # are never removed, so an unknown ID that got a lock would keep it for good.
    assert not bank._locks


# `operation` is typed Callable[..., ...], so passing a str needs no type: ignore.


@OPERATIONS
async def test_operation_with_string_account_id_raises_type_error(
    bank: Bank, opened_account: Account, operation: Callable[..., Awaitable[Transaction]]
) -> None:
    with pytest.raises(TypeError, match=re.escape("account_id must be a UUID, not str")):
        await operation(bank, str(opened_account.id), usd("10.00"), performed_by=SYSTEM_USER_ID)


@OPERATIONS
async def test_operation_with_string_performed_by_raises_type_error(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
) -> None:
    with pytest.raises(TypeError, match=re.escape("performed_by must be a UUID, not str")):
        await operation(bank, opened_account.id, usd("10.00"), performed_by=str(SYSTEM_USER_ID))

    # Nothing downstream checks performed_by: without Bank's guard, the str would be stored.
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1


@OPERATIONS
async def test_operation_stores_nothing_when_ledger_write_fails(
    bank: Bank,
    storage: InMemoryStorage,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
) -> None:
    crashing_bank = Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await operation(crashing_bank, opened_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID)

    # The ledger write failed, so the balance change staged in the same unit of work was dropped.
    assert (await bank.get_account(opened_account.id)).balance == usd("100.00")


@OPERATIONS
async def test_operation_stores_no_ledger_entry_when_account_write_fails(
    storage: InMemoryStorage,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
) -> None:
    crashing_bank = Bank(
        new_uow=lambda: CrashingAccountUpdatesUnitOfWork(storage), clock=fixed_clock
    )

    with pytest.raises(SimulatedCrashError):
        await operation(crashing_bank, opened_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID)

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1  # no entry for a balance change that was never stored


# Concurrency. asyncio.timeout(1) is a hang guard, not a wait: a lock that is never released
# fails the test instead of freezing the suite. A passing test takes milliseconds.


async def test_concurrent_withdrawals_on_one_account_cannot_overdraw(
    bank: Bank, racing_bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account
) -> None:
    # gather, not a TaskGroup: five failures are expected, and a TaskGroup would cancel the
    # other tasks at the first one. return_exceptions=True collects them as results.
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            *(
                racing_bank.withdraw(opened_account.id, usd("20.00"), performed_by=SYSTEM_USER_ID)
                for _ in range(10)
            ),
            return_exceptions=True,
        )

    assert Counter(type(result) for result in results) == {
        Transaction: 5,
        InsufficientFundsError: 5,
    }
    assert (await bank.get_account(opened_account.id)).balance == usd("0.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    # Catches a lost update on its own: without the lock, the ledger has ten withdrawals.
    assert Counter(transaction.type for transaction in ledger) == {
        TransactionType.DEPOSIT: 1,
        TransactionType.WITHDRAWAL: 5,
    }


async def test_concurrent_deposits_on_one_account_lose_no_update(
    bank: Bank, racing_bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account
) -> None:
    async with asyncio.timeout(1):
        await asyncio.gather(
            *(
                racing_bank.deposit(opened_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID)
                for _ in range(10)
            )
        )

    assert (await bank.get_account(opened_account.id)).balance == usd("200.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 11


async def test_operation_on_another_account_does_not_wait_for_a_locked_account(
    bank: Bank, storage: InMemoryStorage, opened_account: Account
) -> None:
    second = await bank.open_account(opened_account.client_id, Currency.USD, usd("100.00"))
    reached = asyncio.Event()
    release = asyncio.Event()
    # Each balance operation opens two units of work: a read-only existence check before the
    # lock, then the locked one. So the withdrawal gets a plain unit and then the gate (its
    # locked unit); the deposit gets two plain ones.
    units = iter(
        [
            InMemoryUnitOfWork(storage),
            GatedUnitOfWork(storage, reached=reached, release=release),
            InMemoryUnitOfWork(storage),
            InMemoryUnitOfWork(storage),
        ]
    )
    gated_bank = Bank(new_uow=lambda: next(units), clock=fixed_clock)

    async with asyncio.TaskGroup() as tg:
        paused = tg.create_task(
            gated_bank.withdraw(opened_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID)
        )
        async with asyncio.timeout(1):
            await reached.wait()  # the withdrawal holds the first account's lock, paused
            # The same Bank: a second one would have its own locks and never wait anyway.
            await gated_bank.deposit(second.id, usd("10.00"), performed_by=SYSTEM_USER_ID)
        assert not paused.done()  # it really was still holding the lock
        release.set()

    assert (await bank.get_account(opened_account.id)).balance == usd("90.00")
    assert (await bank.get_account(second.id)).balance == usd("110.00")


# Transfers (CR 07). The sender is `opened_account` (Ann Smith), the receiver
# `opened_other_account` (Ben Jones), both from conftest; both start with 100.00 USD.


async def test_transfer_moves_money_and_returns_outgoing_entry(
    bank: Bank, opened_account: Account, opened_other_account: Account
) -> None:
    user_id = uuid4()

    outgoing = await bank.transfer(
        opened_account.id, opened_other_account.id, usd("30.00"), performed_by=user_id
    )

    assert outgoing.type is TransactionType.TRANSFER_OUT
    assert outgoing.account_id == opened_account.id
    assert outgoing.balance_after == usd("70.00")
    assert outgoing.performed_by == user_id
    assert outgoing.timestamp == FIXED_TIME
    assert (await bank.get_account(opened_account.id)).balance == usd("70.00")
    assert (await bank.get_account(opened_other_account.id)).balance == usd("130.00")


async def test_transfer_records_double_entry_in_both_ledgers(
    bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, opened_other_account: Account
) -> None:
    outgoing = await bank.transfer(
        opened_account.id,
        opened_other_account.id,
        usd("30.00"),
        performed_by=SYSTEM_USER_ID,
        title="Rent",
    )

    async with new_uow() as uow:
        sender_ledger = await uow.transactions.list_by_account(opened_account.id)
        receiver_ledger = await uow.transactions.list_by_account(opened_other_account.id)
    assert len(sender_ledger) == 2  # the opening deposit, then the TRANSFER_OUT
    assert sender_ledger[-1] == outgoing
    assert len(receiver_ledger) == 2
    incoming = receiver_ledger[-1]
    assert incoming.type is TransactionType.TRANSFER_IN
    assert incoming.transfer_id == outgoing.transfer_id
    assert incoming.title == "Rent"
    assert incoming.client_name == "Ben Jones"
    assert incoming.balance_after == usd("130.00")


@pytest.mark.parametrize(
    ("receiver_currency", "money", "title", "error", "message"),
    [
        (
            Currency.EUR,
            usd("10.00"),
            None,
            CurrencyMismatchError,
            "Currency mismatch: cannot combine EUR with USD",
        ),
        (
            Currency.USD,
            Money(Decimal("10.00"), Currency.EUR),
            None,
            CurrencyMismatchError,
            "Currency mismatch: cannot combine USD with EUR",
        ),
        (
            Currency.USD,
            usd("0.00"),
            None,
            InvalidAmountError,
            "Invalid amount 0.00 USD: must be positive",
        ),
        (
            Currency.USD,
            usd("100.01"),
            None,
            InsufficientFundsError,
            "Insufficient funds: requested 100.01 USD, balance is 100.00 USD",
        ),
        (
            Currency.USD,
            usd("10.00"),
            "x" * (MAX_TITLE_LENGTH + 1),
            InvalidTransferTitleError,
            "Invalid transfer title: must be at most 140 characters",
        ),
    ],
    ids=[
        "receiver-other-currency",
        "money-other-currency",
        "zero-amount",
        "more-than-balance",
        "title-too-long",
    ],
)
async def test_transfer_with_invalid_input_raises_and_stores_nothing(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    receiver_currency: Currency,
    money: Money,
    title: str | None,
    error: type[BankingError],
    message: str,
) -> None:
    client = await bank.create_client("Ben Jones")
    zero = Money(Decimal("0.00"), receiver_currency)
    receiver = await bank.open_account(client.id, receiver_currency, zero)

    with pytest.raises(error, match=re.escape(message)):
        await bank.transfer(
            opened_account.id, receiver.id, money, performed_by=SYSTEM_USER_ID, title=title
        )

    assert (await bank.get_account(opened_account.id)).balance == usd("100.00")
    assert (await bank.get_account(receiver.id)).balance == zero
    async with new_uow() as uow:
        sender_ledger = await uow.transactions.list_by_account(opened_account.id)
        receiver_ledger = await uow.transactions.list_by_account(receiver.id)
    assert len(sender_ledger) == 1  # only the opening deposit
    assert receiver_ledger == []  # a zero opening balance records nothing


async def test_transfer_to_same_account_raises_and_stores_nothing(
    bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account
) -> None:
    # A hang guard: the same asyncio.Lock taken twice would wait forever (it is not reentrant).
    async with asyncio.timeout(1):
        with pytest.raises(
            SameAccountTransferError,
            match=re.escape(f"Cannot transfer from account {opened_account.id} to itself"),
        ):
            await bank.transfer(
                opened_account.id, opened_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID
            )

    assert (await bank.get_account(opened_account.id)).balance == usd("100.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1


@pytest.mark.parametrize("side", ["sender", "receiver"])
async def test_transfer_with_closed_account_raises_and_stores_nothing(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    side: str,
) -> None:
    closed_id = {"sender": opened_account.id, "receiver": opened_other_account.id}[side]
    await close_in_storage(new_uow, closed_id)

    with pytest.raises(AccountClosedError, match=re.escape(f"Account {closed_id} is closed")):
        await bank.transfer(
            opened_account.id, opened_other_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID
        )

    assert (await bank.get_account(opened_account.id)).balance == usd("100.00")
    assert (await bank.get_account(opened_other_account.id)).balance == usd("100.00")
    async with new_uow() as uow:
        sender_ledger = await uow.transactions.list_by_account(opened_account.id)
        receiver_ledger = await uow.transactions.list_by_account(opened_other_account.id)
    assert len(sender_ledger) == len(receiver_ledger) == 1


@pytest.mark.parametrize("side", ["sender", "receiver"])
async def test_transfer_with_unknown_account_raises_account_not_found(
    bank: Bank, opened_account: Account, opened_other_account: Account, side: str
) -> None:
    unknown_id = uuid4()
    source, target = {
        "sender": (unknown_id, opened_other_account.id),
        "receiver": (opened_account.id, unknown_id),
    }[side]

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await bank.transfer(source, target, usd("10.00"), performed_by=SYSTEM_USER_ID)


@pytest.mark.parametrize("name", ["from_account_id", "to_account_id", "performed_by"])
async def test_transfer_with_string_id_raises_type_error(
    bank: Bank, opened_account: Account, opened_other_account: Account, name: str
) -> None:
    valid = {
        "from_account_id": opened_account.id,
        "to_account_id": opened_other_account.id,
        "performed_by": SYSTEM_USER_ID,
    }
    arguments = valid | {name: str(valid[name])}
    # Callable[..., ...] lets the test pass a str without a type: ignore.
    transfer: Callable[..., Awaitable[Transaction]] = bank.transfer

    with pytest.raises(TypeError, match=re.escape(f"{name} must be a UUID, not str")):
        await transfer(money=usd("10.00"), **arguments)


@pytest.mark.parametrize(
    "fail_at", [1, 2, 3, 4], ids=["first-write", "second-write", "third-write", "fourth-write"]
)
async def test_transfer_stores_nothing_when_any_write_fails(
    bank: Bank,
    storage: InMemoryStorage,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    fail_at: int,
) -> None:
    # The fixtures opened both accounts through `bank`, so their writes were not counted.
    writes = WriteCounter(fail_at)
    crashing_bank = Bank(
        new_uow=lambda: CountingUnitOfWork(storage, writes=writes), clock=fixed_clock
    )

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.transfer(
            opened_account.id, opened_other_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID
        )

    # All four writes were staged in one unit of work, so a failure at any of them stores none.
    assert (await bank.get_account(opened_account.id)).balance == usd("100.00")
    assert (await bank.get_account(opened_other_account.id)).balance == usd("100.00")
    async with new_uow() as uow:
        sender_ledger = await uow.transactions.list_by_account(opened_account.id)
        receiver_ledger = await uow.transactions.list_by_account(opened_other_account.id)
    assert len(sender_ledger) == len(receiver_ledger) == 1


# Transfer concurrency. Both tests use `racing_bank`: through the plain `bank` nothing suspends,
# so even locks in request order (or no locks at all) could neither deadlock nor race.


async def test_concurrent_opposite_transfers_do_not_deadlock(
    bank: Bank,
    racing_bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
) -> None:
    pairs = (
        (opened_account.id, opened_other_account.id),
        (opened_other_account.id, opened_account.id),
    )

    # A hang guard: a deadlock fails the test instead of freezing the suite.
    async with asyncio.timeout(1):
        await asyncio.gather(
            *(
                racing_bank.transfer(source, target, usd("1.00"), performed_by=SYSTEM_USER_ID)
                for _ in range(50)
                for source, target in pairs
            )
        )

    assert (await bank.get_account(opened_account.id)).balance == usd("100.00")
    assert (await bank.get_account(opened_other_account.id)).balance == usd("100.00")
    async with new_uow() as uow:
        sender_ledger = await uow.transactions.list_by_account(opened_account.id)
    assert Counter(transaction.type for transaction in sender_ledger) == {
        TransactionType.DEPOSIT: 1,
        TransactionType.TRANSFER_OUT: 50,
        TransactionType.TRANSFER_IN: 50,
    }


@pytest.mark.parametrize(
    ("deposit_into", "sender_balance", "receiver_balance"),
    [("sender", "100.00", "200.00"), ("receiver", "0.00", "300.00")],
    ids=["sender", "receiver"],
)
async def test_concurrent_transfers_and_deposits_lose_no_update(
    bank: Bank,
    racing_bank: Bank,
    opened_account: Account,
    opened_other_account: Account,
    deposit_into: str,
    sender_balance: str,
    receiver_balance: str,
) -> None:
    deposit_id = {"sender": opened_account.id, "receiver": opened_other_account.id}[deposit_into]

    async with asyncio.timeout(1):
        await asyncio.gather(
            *(
                racing_bank.transfer(
                    opened_account.id,
                    opened_other_account.id,
                    usd("10.00"),
                    performed_by=SYSTEM_USER_ID,
                )
                for _ in range(10)
            ),
            *(
                racing_bank.deposit(deposit_id, usd("10.00"), performed_by=SYSTEM_USER_ID)
                for _ in range(10)
            ),
        )

    assert (await bank.get_account(opened_account.id)).balance == usd(sender_balance)
    assert (await bank.get_account(opened_other_account.id)).balance == usd(receiver_balance)


# Statements (CR 08). Range tests use `dated_bank`, whose clock moves one day per call, so each
# operation gets its own timestamp. `counting_bank` counts the units of work a call opens.


@pytest.fixture
def stepping_clock() -> Clock:
    """A clock whose n-th call (counting from 0) returns FIXED_TIME + n days."""
    # A closure: the lambda keeps `days` alive between calls, like a private counter field.
    days = itertools.count()
    return lambda: FIXED_TIME + timedelta(days=next(days))


def day(n: int) -> datetime:
    """The time the stepping clock returns on its n-th call."""
    return FIXED_TIME + timedelta(days=n)


@pytest.fixture
def dated_bank(new_uow: UnitOfWorkFactory, stepping_clock: Clock) -> Bank:
    """A Bank over the test's ``storage`` whose clock moves one day per call."""
    return Bank(new_uow=new_uow, clock=stepping_clock)


@pytest.fixture
async def dated_account(dated_bank: Bank) -> Account:
    """Ann Smith's USD account with one entry per day (only operations call the clock).

    Day 0: opened with 100.00; day 1: deposit 50.00; day 2: withdraw 30.00; day 3: deposit
    20.00. Balance 140.00.
    """
    client = await dated_bank.create_client("Ann Smith")
    account = await dated_bank.open_account(client.id, Currency.USD, usd("100.00"))
    await dated_bank.deposit(account.id, usd("50.00"), performed_by=SYSTEM_USER_ID)
    await dated_bank.withdraw(account.id, usd("30.00"), performed_by=SYSTEM_USER_ID)
    await dated_bank.deposit(account.id, usd("20.00"), performed_by=SYSTEM_USER_ID)
    return account


@pytest.fixture
def opened_units() -> list[InMemoryUnitOfWork]:
    """Every unit of work ``counting_bank`` creates, in order."""
    return []


@pytest.fixture
def counting_bank(storage: InMemoryStorage, opened_units: list[InMemoryUnitOfWork]) -> Bank:
    """A Bank over the test's ``storage`` that records each unit of work it opens."""

    def new_uow() -> InMemoryUnitOfWork:
        uow = InMemoryUnitOfWork(storage)
        opened_units.append(uow)
        return uow

    return Bank(new_uow=new_uow, clock=fixed_clock)


async def test_statement_without_range_covers_full_history(
    bank: Bank, opened_account: Account
) -> None:
    deposit = await bank.deposit(opened_account.id, usd("50.00"), performed_by=SYSTEM_USER_ID)
    withdrawal = await bank.withdraw(opened_account.id, usd("30.00"), performed_by=SYSTEM_USER_ID)

    statement = await bank.statement(opened_account.id)

    assert statement.start is None
    assert statement.end is None
    assert statement.opening_balance == usd("0.00")
    # The opening deposit, then the two operations: every entry the account has.
    assert [t.type for t in statement.transactions] == [
        TransactionType.DEPOSIT,
        TransactionType.DEPOSIT,
        TransactionType.WITHDRAWAL,
    ]
    assert [t.id for t in statement.transactions[1:]] == [deposit.id, withdrawal.id]
    assert statement.closing_balance == (await bank.get_account(opened_account.id)).balance


async def test_statement_contains_only_that_accounts_transactions(
    bank: Bank, opened_account: Account, opened_other_account: Account
) -> None:
    # Ann also has an EUR account, and Ben sends her money back: neither shows in her USD view.
    eur = await bank.open_account(
        opened_account.client_id, Currency.EUR, Money(Decimal("50.00"), Currency.EUR)
    )
    await bank.transfer(
        opened_account.id, opened_other_account.id, usd("10.00"), performed_by=uuid4()
    )
    await bank.transfer(
        opened_other_account.id, opened_account.id, usd("5.00"), performed_by=uuid4()
    )

    usd_statement = await bank.statement(opened_account.id)
    eur_statement = await bank.statement(eur.id)

    assert {t.account_id for t in usd_statement.transactions} == {opened_account.id}
    assert [t.type for t in usd_statement.transactions] == [
        TransactionType.DEPOSIT,
        TransactionType.TRANSFER_OUT,
        TransactionType.TRANSFER_IN,
    ]
    assert {t.account_id for t in eur_statement.transactions} == {eur.id}
    assert eur_statement.closing_balance == Money(Decimal("50.00"), Currency.EUR)


async def test_statement_of_unknown_account_raises_account_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await bank.statement(unknown_id)


async def test_statement_of_unknown_account_with_naive_bound_raises_account_not_found(
    bank: Bank,
) -> None:
    unknown_id = uuid4()

    # Naive on purpose: the account is looked up before the bounds are checked.
    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await bank.statement(unknown_id, start=datetime(2026, 1, 1))


async def test_statement_with_string_account_id_raises_type_error(
    bank: Bank, opened_account: Account
) -> None:
    with pytest.raises(TypeError, match=re.escape("account_id must be a UUID, not str")):
        await bank.statement(str(opened_account.id))  # type: ignore[arg-type]  # runtime guard


async def test_statement_reads_in_one_unit_of_work(
    counting_bank: Bank, opened_units: list[InMemoryUnitOfWork], dated_account: Account
) -> None:
    # With a start, so both ledger queries (period and earlier entries) run.
    await counting_bank.statement(dated_account.id, start=day(1))

    assert len(opened_units) == 1


async def test_statement_returns_account_period_balances_and_transactions_oldest_first(
    dated_bank: Bank, dated_account: Account
) -> None:
    statement = await dated_bank.statement(dated_account.id, start=day(1))

    assert statement.account.id == dated_account.id
    assert statement.start == day(1)
    assert statement.end is None
    assert statement.opening_balance == usd("100.00")
    assert [t.timestamp for t in statement.transactions] == [day(1), day(2), day(3)]
    assert statement.total_in == usd("70.00")
    assert statement.total_out == usd("30.00")
    assert statement.closing_balance == usd("140.00")


async def test_statement_with_range_includes_start_and_excludes_end(
    dated_bank: Bank, dated_account: Account
) -> None:
    statement = await dated_bank.statement(dated_account.id, start=day(1), end=day(3))

    # Half-open [day 1, day 3): the day 3 deposit, exactly at `end`, is left out.
    assert [t.timestamp for t in statement.transactions] == [day(1), day(2)]
    assert statement.closing_balance == usd("120.00")


# `start` sits exactly on an entry's timestamp: that entry is in the period, so it must not
# also be counted in the opening balance.
@pytest.mark.parametrize(
    ("start_day", "opening"), [(1, "100.00"), (3, "120.00")], ids=["day_1", "day_3"]
)
async def test_statement_opening_balance_sums_entries_before_start(
    dated_bank: Bank, dated_account: Account, start_day: int, opening: str
) -> None:
    statement = await dated_bank.statement(dated_account.id, start=day(start_day))

    assert statement.opening_balance == usd(opening)


async def test_statement_closing_equals_opening_plus_in_minus_out(
    dated_bank: Bank, dated_account: Account
) -> None:
    partner = await dated_bank.create_client("Ben Jones")
    partner_account = await dated_bank.open_account(partner.id, Currency.USD, usd("100.00"))
    await dated_bank.transfer(
        dated_account.id, partner_account.id, usd("10.00"), performed_by=SYSTEM_USER_ID
    )
    await dated_bank.transfer(
        partner_account.id, dated_account.id, usd("5.00"), performed_by=SYSTEM_USER_ID
    )

    statement = await dated_bank.statement(dated_account.id, start=day(2))

    assert statement.closing_balance == (
        statement.opening_balance + statement.total_in - statement.total_out
    )
    # Account computes its balance on its own: this also catches a type counted the wrong way.
    assert statement.closing_balance == (await dated_bank.get_account(dated_account.id)).balance


async def test_statement_stores_bounds_in_utc(dated_bank: Bank, dated_account: Account) -> None:
    utc_plus_2 = timezone(timedelta(hours=2))

    statement = await dated_bank.statement(
        dated_account.id, start=day(1).astimezone(utc_plus_2), end=day(3).astimezone(utc_plus_2)
    )

    # The same instants, now in UTC.
    assert statement.start == day(1)
    assert statement.end == day(3)
    assert statement.start.tzinfo is UTC
    assert statement.end.tzinfo is UTC


NAIVE_TIME = datetime(2026, 1, 15, 9, 30)  # naive on purpose


# The bounds are typed `datetime | None`, but parametrize values are not type-checked, so the
# `date` case needs no type: ignore; at runtime the ledger's guard rejects it.
@pytest.mark.parametrize(
    ("start", "end", "error", "message"),
    [
        (NAIVE_TIME, None, ValueError, f"start must be timezone-aware, got {NAIVE_TIME!r}"),
        (date(2026, 1, 15), None, TypeError, "start must be a datetime, not date"),
        (day(2), day(1), ValueError, f"start must not be after end, got {day(2)} and {day(1)}"),
    ],
    ids=["naive_start", "date_start", "start_after_end"],
)
async def test_statement_with_invalid_bounds_raises(
    bank: Bank,
    opened_account: Account,
    start: datetime | None,
    end: datetime | None,
    error: type[Exception],
    message: str,
) -> None:
    with pytest.raises(error, match=re.escape(message)):
        await bank.statement(opened_account.id, start=start, end=end)


# Balances report (CR 08).


async def test_balances_report_lists_every_client_with_accounts_in_order(bank: Bank) -> None:
    ann = await bank.create_client("Ann Smith")
    ben = await bank.create_client("Ben Jones")  # no accounts: still in the report
    usd_account = await bank.open_account(ann.id, Currency.USD, usd("100.00"))
    eur_account = await bank.open_account(
        ann.id, Currency.EUR, Money(Decimal("50.00"), Currency.EUR)
    )

    report = await bank.balances_report()

    assert [entry.client.id for entry in report.clients] == [ann.id, ben.id]
    assert [[account.id for account in entry.accounts] for entry in report.clients] == [
        [usd_account.id, eur_account.id],
        [],
    ]
    assert [account.balance for account in report.clients[0].accounts] == [
        usd("100.00"),
        Money(Decimal("50.00"), Currency.EUR),
    ]


async def test_balances_report_totals_balances_per_currency(
    bank: Bank, opened_account: Account, opened_other_account: Account
) -> None:
    await bank.open_account(
        opened_account.client_id, Currency.EUR, Money(Decimal("50.00"), Currency.EUR)
    )
    await bank.deposit(opened_other_account.id, usd("25.50"), performed_by=SYSTEM_USER_ID)

    report = await bank.balances_report()

    assert report.totals == {
        Currency.USD: usd("225.50"),
        Currency.EUR: Money(Decimal("50.00"), Currency.EUR),
    }


async def test_balances_report_of_empty_bank_is_empty(bank: Bank) -> None:
    report = await bank.balances_report()

    assert report.clients == ()
    assert report.totals == {}


async def test_balances_report_reads_in_one_unit_of_work(
    bank: Bank, counting_bank: Bank, opened_units: list[InMemoryUnitOfWork]
) -> None:
    # Two clients, one with an account: one block per read would open more than one unit.
    client = await bank.create_client("Ann Smith")
    await bank.create_client("Ben Jones")
    await bank.open_account(client.id, Currency.USD, usd("100.00"))

    await counting_bank.balances_report()

    assert len(opened_units) == 1
