"""Tests for banking.bank: the async Bank service for clients, accounts and their money."""

import asyncio
import dataclasses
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
from banking.audit import AUDIT_LOG_MAX_LIMIT, AuditAction, AuditEntry, AuditLogPage
from banking.bank import Bank
from banking.client import ANONYMISED_CLIENT_NAME, Client, ClientStatus
from banking.exceptions import (
    AccountClosedError,
    AccountNotEmptyError,
    AccountNotFoundError,
    BankingError,
    ClientAnonymisedError,
    ClientClosedError,
    ClientNotClosedError,
    ClientNotFoundError,
    CurrencyMismatchError,
    IdempotencyKeyInUseError,
    IdempotencyKeyReusedError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidClientNameError,
    InvalidTransferTitleError,
    InvalidUsernameError,
    SameAccountTransferError,
    TransactionNotFoundError,
    UsernameTakenError,
    UserNotFoundError,
)
from banking.idempotency import IDEMPOTENCY_KEY_TTL, IdempotencyRecord
from banking.in_memory import InMemoryStorage, InMemoryUnitOfWork
from banking.money import Currency, Money
from banking.repositories import (
    AccountRepository,
    AuditLogRepository,
    ClientRepository,
    IdempotencyRepository,
    TransactionRepository,
    UserRepository,
)
from banking.transaction import (
    MAX_TITLE_LENGTH,
    Clock,
    Transaction,
    TransactionType,
)
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import MAX_USERNAME_LENGTH, Role, User
from helpers import (
    FIXED_TIME,
    TEST_PASSWORD_HASH,
    TEST_USER_ID,
    UNKNOWN_ID,
    SettableClock,
    YieldingUnitOfWork,
    add_client,
    close_client_of,
    fixed_clock,
    usd,
)

# Every test builds its data through the `bank` fixture and asserts through Bank's methods, or
# reads the committed storage through `new_uow` (the same storage the `bank` fixture uses).


# Hand-written fakes for the atomicity tests: each makes one storage write fail, a failure the
# real in-memory storage can't produce on demand. They are injected the way production code is
# wired, through Bank's unit-of-work factory. One fake per write, so a Bank that splits the two
# writes into separate units of work is caught whichever write it does first.


class SimulatedCrashError(Exception):
    """Stands in for a storage failure (a lost connection, a full disk)."""


class CrashingLedger:
    """A TransactionRepository whose writes (append, redact_client_name) always fail."""

    async def append(self, transaction: Transaction) -> None:
        raise SimulatedCrashError

    async def get(self, transaction_id: UUID) -> Transaction:
        raise TransactionNotFoundError(transaction_id)  # an empty ledger: nothing was appended

    async def list_by_account(
        self, account_id: UUID, *, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        return []

    async def redact_client_name(self, client_id: UUID, *, placeholder: str) -> None:
        raise SimulatedCrashError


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


class CrashingClients:
    """A ClientRepository whose add() always fails."""

    async def add(self, client: Client) -> None:
        raise SimulatedCrashError

    async def get(self, client_id: UUID) -> Client:
        raise SimulatedCrashError

    async def update(self, client: Client) -> None:
        raise SimulatedCrashError

    async def list_all(self) -> list[Client]:
        return []


class CrashingClientsUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose client repository fails."""

    @property
    @override
    def clients(self) -> ClientRepository:  # Protocol type: mypy checks the fake
        return CrashingClients()


class CrashingClientUpdates:
    """A ClientRepository that reads normally but whose update() always fails."""

    def __init__(self, inner: ClientRepository) -> None:
        self._inner: Final = inner

    async def add(self, client: Client) -> None:
        await self._inner.add(client)

    async def get(self, client_id: UUID) -> Client:
        return await self._inner.get(client_id)

    async def update(self, client: Client) -> None:
        raise SimulatedCrashError

    async def list_all(self) -> list[Client]:
        return await self._inner.list_all()


class CrashingClientUpdatesUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose client updates fail (reads still work).

    CrashingClients fails on get(), before a rename could log anything; this one fails on the
    rename's own write, so it shows whether an entry was logged before it.
    """

    @property
    @override
    def clients(self) -> ClientRepository:  # Protocol type: mypy checks the fake
        return CrashingClientUpdates(super().clients)


class CrashingUsers:
    """A UserRepository whose every method fails."""

    async def add(self, user: User) -> None:
        raise SimulatedCrashError

    async def get(self, user_id: UUID) -> User:
        raise SimulatedCrashError

    async def get_by_username(self, username: str) -> User:
        raise SimulatedCrashError

    async def update(self, user: User) -> None:
        raise SimulatedCrashError

    async def get_by_client(self, client_id: UUID) -> User | None:
        raise SimulatedCrashError

    async def delete(self, user_id: UUID) -> None:
        raise SimulatedCrashError


class CrashingUsersUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose user repository fails."""

    @property
    @override
    def users(self) -> UserRepository:  # Protocol type: mypy checks the fake
        return CrashingUsers()


class CrashingAuditLog:
    """An AuditLogRepository whose append() always fails."""

    async def append(self, entry: AuditEntry) -> None:
        raise SimulatedCrashError

    async def list_newest_first(self, *, limit: int, offset: int) -> list[AuditEntry]:
        return []

    async def count(self) -> int:
        return 0


class CrashingAuditLogUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose audit log fails: after the action's writes were staged."""

    @property
    @override
    def audit_log(self) -> AuditLogRepository:  # Protocol type: mypy checks the fake
        return CrashingAuditLog()


# For transfers (CR 07) and closing a client (CR 14): fail the N-th write of the whole
# operation. The counter is shared by every unit of work the factory makes, so "write 3 fails"
# means write 3 of the operation even if a (wrong) Bank split it over two units of work: the
# test then fails because half the operation was stored, not through a confusing DID NOT RAISE.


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
    """A TransactionRepository that counts append() and redact_client_name() with a WriteCounter."""

    def __init__(self, inner: TransactionRepository, writes: WriteCounter) -> None:
        self._inner: Final = inner
        self._writes: Final = writes

    async def append(self, transaction: Transaction) -> None:
        self._writes.tick()
        await self._inner.append(transaction)

    async def get(self, transaction_id: UUID) -> Transaction:
        return await self._inner.get(transaction_id)

    async def list_by_account(
        self, account_id: UUID, *, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        return await self._inner.list_by_account(account_id, start=start, end=end)

    async def redact_client_name(self, client_id: UUID, *, placeholder: str) -> None:
        self._writes.tick()  # one call, one write: a database does it in one UPDATE
        await self._inner.redact_client_name(client_id, placeholder=placeholder)


class CountingClients:
    """A ClientRepository that counts add() and update() with a WriteCounter (CR 14)."""

    def __init__(self, inner: ClientRepository, writes: WriteCounter) -> None:
        self._inner: Final = inner
        self._writes: Final = writes

    async def add(self, client: Client) -> None:
        self._writes.tick()
        await self._inner.add(client)

    async def get(self, client_id: UUID) -> Client:
        return await self._inner.get(client_id)

    async def update(self, client: Client) -> None:
        self._writes.tick()
        await self._inner.update(client)

    async def list_all(self) -> list[Client]:
        return await self._inner.list_all()


class CountingUsers:
    """A UserRepository that counts add(), update() and delete() with a WriteCounter."""

    def __init__(self, inner: UserRepository, writes: WriteCounter) -> None:
        self._inner: Final = inner
        self._writes: Final = writes

    async def add(self, user: User) -> None:
        self._writes.tick()
        await self._inner.add(user)

    async def get(self, user_id: UUID) -> User:
        return await self._inner.get(user_id)

    async def get_by_username(self, username: str) -> User:
        return await self._inner.get_by_username(username)

    async def update(self, user: User) -> None:
        self._writes.tick()
        await self._inner.update(user)

    async def get_by_client(self, client_id: UUID) -> User | None:
        return await self._inner.get_by_client(client_id)

    async def delete(self, user_id: UUID) -> None:
        self._writes.tick()
        await self._inner.delete(user_id)


class CountingAuditLog:
    """An AuditLogRepository that counts append() with a WriteCounter (CR 14)."""

    def __init__(self, inner: AuditLogRepository, writes: WriteCounter) -> None:
        self._inner: Final = inner
        self._writes: Final = writes

    async def append(self, entry: AuditEntry) -> None:
        self._writes.tick()
        await self._inner.append(entry)

    async def list_newest_first(self, *, limit: int, offset: int) -> list[AuditEntry]:
        return await self._inner.list_newest_first(limit=limit, offset=offset)

    async def count(self) -> int:
        return await self._inner.count()


class CountingUnitOfWork(InMemoryUnitOfWork):
    """An InMemoryUnitOfWork whose writes all go through a shared WriteCounter.

    Accounts and the ledger since CR 07; clients, users and the audit log since CR 14, for
    close_client. A transfer writes none of the three, so its write count is unchanged.
    """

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

    @property
    @override
    def clients(self) -> ClientRepository:
        return CountingClients(super().clients, self._writes)

    @property
    @override
    def users(self) -> UserRepository:
        return CountingUsers(super().users, self._writes)

    @property
    @override
    def audit_log(self) -> AuditLogRepository:
        return CountingAuditLog(super().audit_log, self._writes)


# Fakes for the concurrency tests. The in-memory repositories are `async def` but never
# suspend, so without a fake every Bank operation runs to the end in one go and no race can
# happen. Each fake pauses where a database round trip would: just before the commit.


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
    client = await add_client(bank, "  Ann Smith ")

    assert client.name == "Ann Smith"
    assert client.status is ClientStatus.ACTIVE


async def test_bank_stores_clients_through_injected_unit_of_work_factory(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await add_client(bank, "Ann Smith")

    # Read back without Bank: Bank wrote to the injected storage and keeps no store of its own.
    async with new_uow() as uow:
        stored = await uow.clients.get(client.id)

    assert stored.id == client.id
    assert stored.name == "Ann Smith"


async def test_get_client_returns_created_client(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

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
        await add_client(bank, "   ")

    assert await bank.list_clients() == []


async def test_create_client_allows_duplicate_names(bank: Bank) -> None:
    first = await add_client(bank, "Ann Smith")
    second = await add_client(bank, "Ann Smith")

    clients = await bank.list_clients()

    assert first.id != second.id
    assert [client.id for client in clients] == [first.id, second.id]


async def test_list_clients_returns_all_clients_in_creation_order(bank: Bank) -> None:
    ann = await add_client(bank, "Ann Smith")
    bob = await add_client(bank, "Bob Jones")
    cara = await add_client(bank, "Cara Lee")

    clients = await bank.list_clients()

    assert [client.id for client in clients] == [ann.id, bob.id, cara.id]


async def test_list_clients_without_clients_returns_empty_list(bank: Bank) -> None:
    clients = await bank.list_clients()

    assert clients == []


async def test_changing_a_returned_client_changes_nothing_stored(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    # The domain method on the returned snapshot, not bank.rename_client: nothing is stored.
    client.rename("Ann Jones")

    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Smith"


async def test_open_account_returns_open_account_with_initial_balance(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    account = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )

    assert account.client_id == client.id
    assert account.currency is Currency.USD
    assert account.balance == usd("100.00")
    assert account.status is AccountStatus.OPEN


async def test_open_account_with_positive_balance_records_opening_deposit(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await add_client(bank, "Ann Smith")

    account = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )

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
    assert opening.performed_by == TEST_USER_ID  # the performed_by argument
    assert opening.timestamp == FIXED_TIME  # the injected clock reached the transaction


async def test_open_account_with_zero_balance_records_no_transaction(
    bank: Bank, new_uow: UnitOfWorkFactory, admin: User
) -> None:
    client = await add_client(bank, "Ann Smith")

    account = await bank.open_account(
        client.id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID
    )

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(account.id)
    assert ledger == []
    loaded = await bank.get_account(account.id, actor=admin)
    assert loaded.balance == usd("0.00")


async def test_open_account_for_unknown_client_raises_client_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
        await bank.open_account(unknown_id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID)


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
    client = await add_client(bank, "Ann Smith")

    with pytest.raises(error, match=re.escape(message)):
        await bank.open_account(client.id, currency, initial_balance, performed_by=TEST_USER_ID)

    assert await bank.list_accounts(client.id) == []


async def test_get_account_returns_opened_account(bank: Bank, admin: User) -> None:
    client = await add_client(bank, "Ann Smith")
    account = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )

    loaded = await bank.get_account(account.id, actor=admin)

    assert loaded.id == account.id
    assert loaded.client_id == client.id
    assert loaded.balance == usd("100.00")


async def test_get_unknown_account_raises_account_not_found(bank: Bank, admin: User) -> None:
    unknown_id = uuid4()

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await bank.get_account(unknown_id, actor=admin)


async def test_open_account_stores_account_and_opening_deposit_in_one_unit_of_work(
    bank: Bank, storage: InMemoryStorage
) -> None:
    client = await add_client(bank, "Ann Smith")
    # The same storage as `bank`, but every ledger write fails.
    crashing_bank = Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.open_account(
            client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
        )

    # The ledger write failed, so the account staged in the same unit of work was discarded.
    assert await bank.list_accounts(client.id) == []


async def test_open_account_stores_no_opening_deposit_when_account_write_fails(
    bank: Bank, storage: InMemoryStorage
) -> None:
    client = await add_client(bank, "Ann Smith")
    crashing_bank = Bank(new_uow=lambda: CrashingAccountsUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.open_account(
            client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
        )

    # No account ID exists to query the ledger by, so observe the committed store through its
    # public summary: the client is there, and no account, orphan ledger entry or audit entry
    # (the one entry is add_client's CLIENT_CREATED).
    assert repr(storage) == (
        "InMemoryStorage(clients=1, accounts=0, transactions=0, users=1, idempotency=0, "
        "audit_log=1)"
    )


async def test_client_can_open_several_accounts_in_same_and_other_currencies(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")
    first_usd = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    second_usd = await bank.open_account(
        client.id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID
    )
    eur = await bank.open_account(
        client.id, Currency.EUR, Money(Decimal("0.00"), Currency.EUR), performed_by=TEST_USER_ID
    )

    accounts = await bank.list_accounts(client.id)

    assert [account.id for account in accounts] == [first_usd.id, second_usd.id, eur.id]


async def test_list_accounts_returns_only_that_clients_accounts(bank: Bank) -> None:
    ann = await add_client(bank, "Ann Smith")
    bob = await add_client(bank, "Bob Jones")
    anns_account = await bank.open_account(
        ann.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    await bank.open_account(bob.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID)

    accounts = await bank.list_accounts(ann.id)

    assert [account.id for account in accounts] == [anns_account.id]


async def test_list_accounts_of_client_without_accounts_returns_empty_list(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    accounts = await bank.list_accounts(client.id)

    assert accounts == []


async def test_list_accounts_of_unknown_client_raises_client_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
        await bank.list_accounts(unknown_id)


async def test_rename_client_changes_name(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    renamed = await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)

    assert renamed.id == client.id
    assert renamed.name == "Ann Jones"
    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Jones"


async def test_rename_client_keeps_old_name_in_existing_transactions(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await add_client(bank, "Ann Smith")
    account = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )

    await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(account.id)
    assert [transaction.client_name for transaction in ledger] == ["Ann Smith"]
    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Jones"


async def test_rename_unknown_client_raises_client_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {unknown_id} not found")):
        await bank.rename_client(unknown_id, "Ann Jones", performed_by=TEST_USER_ID)


async def test_rename_client_with_invalid_name_raises_and_keeps_old_name(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    with pytest.raises(
        InvalidClientNameError, match=re.escape("Invalid client name: must not be empty")
    ):
        await bank.rename_client(client.id, "", performed_by=TEST_USER_ID)

    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Smith"


# A string ID, the realistic mistake (an ID straight from JSON), would otherwise give a
# misleading "not found" for a client that exists: a str never equals a UUID key.


@pytest.mark.parametrize(
    ("method", "parameter"),
    [
        ("get_client", "client_id"),
        ("list_accounts", "client_id"),
    ],
)
async def test_lookup_with_string_id_raises_type_error(
    bank: Bank, method: str, parameter: str
) -> None:
    client = await add_client(bank, "Ann Smith")

    # getattr returns Any, so mypy accepts the str argument without a type: ignore.
    with pytest.raises(TypeError, match=re.escape(f"{parameter} must be a UUID, not str")):
        await getattr(bank, method)(str(client.id))


async def test_get_account_with_string_id_raises_type_error(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    with pytest.raises(TypeError, match=re.escape("account_id must be a UUID, not str")):
        await bank.get_account(str(opened_account.id), actor=admin)  # type: ignore[arg-type]  # runtime guard


async def test_rename_client_with_string_id_raises_type_error(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    with pytest.raises(TypeError, match=re.escape("client_id must be a UUID, not str")):
        await bank.rename_client(
            str(client.id),  # type: ignore[arg-type]  # runtime guard
            "Ann Jones",
            performed_by=TEST_USER_ID,
        )


async def test_open_account_with_string_client_id_raises_type_error(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    with pytest.raises(TypeError, match=re.escape("client_id must be a UUID, not str")):
        await bank.open_account(
            str(client.id),  # type: ignore[arg-type]  # runtime guard
            Currency.USD,
            usd("100.00"),
            performed_by=TEST_USER_ID,
        )


def test_bank_repr_shows_unit_of_work_factory_and_clock(new_uow: UnitOfWorkFactory) -> None:
    bank = Bank(new_uow=new_uow, clock=fixed_clock)

    # Function reprs contain memory addresses: compare with the same objects' reprs.
    assert repr(bank) == f"Bank(new_uow={new_uow!r}, clock={fixed_clock!r})"


# Logins (CR 11): create_client also creates the client's customer login, in one unit of work.


async def test_create_client_stores_the_customer_login(bank: Bank) -> None:
    client = await bank.create_client(
        "Ann Smith",
        username="Ann.Smith",
        password_hash=TEST_PASSWORD_HASH,
        performed_by=TEST_USER_ID,
    )

    user = await bank.get_user_by_username("ann.smith")
    assert user.role is Role.CUSTOMER
    assert user.client_id == client.id
    assert user.password_hash == TEST_PASSWORD_HASH
    assert user.username == "ann.smith"  # stored in lower case


async def test_create_client_with_taken_username_raises_and_stores_no_client(
    bank: Bank,
) -> None:
    first = await add_client(bank, "Ann Smith", username="ann.smith")

    with pytest.raises(UsernameTakenError, match=re.escape("Username is already taken")):
        await add_client(bank, "Ann Jones", username="ANN.SMITH")

    # The client was staged in the same unit of work as the login, so it was discarded too.
    assert [client.id for client in await bank.list_clients()] == [first.id]


async def test_create_client_with_invalid_username_raises_and_stores_nothing(
    bank: Bank, storage: InMemoryStorage
) -> None:
    with pytest.raises(InvalidUsernameError):
        await add_client(bank, "Ann Smith", username="ann smith")

    assert repr(storage) == (
        "InMemoryStorage(clients=0, accounts=0, transactions=0, users=0, idempotency=0, "
        "audit_log=0)"
    )


@pytest.mark.parametrize(
    "crashing_uow",
    [CrashingClientsUnitOfWork, CrashingUsersUnitOfWork],
    ids=["client-write", "user-write"],
)
async def test_create_client_stores_nothing_when_a_write_fails(
    storage: InMemoryStorage, crashing_uow: type[InMemoryUnitOfWork]
) -> None:
    crashing_bank = Bank(new_uow=lambda: crashing_uow(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await add_client(crashing_bank, "Ann Smith")

    # Neither a client without a login nor a login without a client.
    assert repr(storage) == (
        "InMemoryStorage(clients=0, accounts=0, transactions=0, users=0, idempotency=0, "
        "audit_log=0)"
    )


async def test_create_client_checks_name_before_username(bank: Bank) -> None:
    # Both are invalid: the name is reported, as it is the first field.
    with pytest.raises(InvalidClientNameError):
        await add_client(bank, "   ", username="ann smith")


async def test_create_admin_stores_an_admin(bank: Bank) -> None:
    admin = await bank.create_admin("Admin", TEST_PASSWORD_HASH)

    loaded = await bank.get_user(admin.id)
    assert loaded.username == "admin"
    assert loaded.role is Role.ADMIN
    assert loaded.client_id is None
    assert loaded.is_active is True


async def test_create_admin_with_taken_username_raises_username_taken(bank: Bank) -> None:
    await add_client(bank, "Ann Smith", username="ann.smith")

    with pytest.raises(UsernameTakenError):
        await bank.create_admin("ann.smith", TEST_PASSWORD_HASH)


# The two ways to create a user, both named "ann.smith", for the race test below.
type _UserCreation = Callable[[Bank], Awaitable[Client | User]]


async def create_ann_client(bank: Bank) -> Client:
    return await add_client(bank, "Ann Smith", username="ann.smith")


async def create_ann_admin(bank: Bank) -> User:
    return await bank.create_admin("ann.smith", TEST_PASSWORD_HASH)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (create_ann_client, create_ann_client),
        (create_ann_admin, create_ann_client),
        (create_ann_admin, create_ann_admin),
    ],
    ids=["client-client", "admin-client", "admin-admin"],
)
async def test_concurrent_user_creation_with_same_username_creates_one(
    racing_bank: Bank, storage: InMemoryStorage, first: _UserCreation, second: _UserCreation
) -> None:
    # racing_bank pauses before each commit: without the users lock, both creations would pass
    # the uniqueness check before either committed.
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            first(racing_bank), second(racing_bank), return_exceptions=True
        )

    assert [type(result) for result in results].count(UsernameTakenError) == 1
    assert len(storage.users) == 1
    # A client is stored only with its login: never one whose login lost the race.
    stored_clients = [result for result in results if isinstance(result, Client)]
    assert len(storage.clients) == len(stored_clients)


# Users (CR 11). These tests store the user directly through the unit of work.


async def store_user(new_uow: UnitOfWorkFactory, user: User) -> None:
    """Store ``user`` without Bank."""
    async with new_uow() as uow:
        await uow.users.add(user)


async def test_get_user_returns_the_stored_user(
    bank: Bank, new_uow: UnitOfWorkFactory, user: User
) -> None:
    await store_user(new_uow, user)

    loaded = await bank.get_user(user.id)

    assert loaded.id == user.id
    assert loaded.username == "ann.smith"


async def test_get_unknown_user_raises_user_not_found(bank: Bank) -> None:
    unknown_id = uuid4()

    with pytest.raises(UserNotFoundError, match=re.escape(f"User {unknown_id} not found")):
        await bank.get_user(unknown_id)


async def test_get_user_with_string_id_raises_type_error(bank: Bank, user: User) -> None:
    with pytest.raises(TypeError, match=re.escape("user_id must be a UUID, not str")):
        await bank.get_user(str(user.id))  # type: ignore[arg-type]  # runtime guard


@pytest.mark.parametrize("username", ["ann.smith", "Ann.Smith", "ANN.SMITH"])
async def test_get_user_by_username_ignores_case(
    bank: Bank, new_uow: UnitOfWorkFactory, user: User, username: str
) -> None:
    await store_user(new_uow, user)

    loaded = await bank.get_user_by_username(username)

    assert loaded.id == user.id


@pytest.mark.parametrize(
    "username",
    ["", "a" * (MAX_USERNAME_LENGTH + 1), "ann smith", "\u212aelvin"],
    ids=["empty", "too-long", "space", "kelvin-sign"],
)
async def test_get_user_by_username_with_name_breaking_the_rules_raises_user_not_found(
    bank: Bank, new_uow: UnitOfWorkFactory, username: str
) -> None:
    # "kelvin" is what .lower() makes of the KELVIN SIGN spelling: it must still not be found.
    kelvin = User(username="kelvin", password_hash=TEST_PASSWORD_HASH, role=Role.ADMIN)
    await store_user(new_uow, kelvin)

    # Only UserNotFoundError, never InvalidUsernameError: login gives one 401 for every case.
    with pytest.raises(UserNotFoundError, match=re.escape("User not found")):
        await bank.get_user_by_username(username)


async def test_get_user_by_username_with_non_string_raises_type_error(bank: Bank) -> None:
    with pytest.raises(TypeError, match=re.escape("username must be a str, not int")):
        await bank.get_user_by_username(42)  # type: ignore[arg-type]  # runtime guard


# Deposits and withdrawals (CR 06). Most tests start from `opened_account` (conftest): 100.00 USD.


async def test_deposit_returns_transaction_and_increases_balance(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    transaction = await bank.deposit(opened_account.id, usd("50.00"), actor=admin)

    assert transaction.type is TransactionType.DEPOSIT
    assert transaction.amount == usd("50.00")
    assert transaction.balance_after == usd("150.00")
    assert transaction.account_id == opened_account.id
    assert transaction.client_id == opened_account.client_id
    assert transaction.client_name == "Ann Smith"
    assert transaction.performed_by == admin.id
    assert transaction.timestamp == FIXED_TIME  # the Bank's clock reached the transaction
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("150.00")


async def test_deposit_records_clients_current_name(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    await bank.rename_client(opened_account.client_id, "Ann Jones", performed_by=TEST_USER_ID)

    transaction = await bank.deposit(opened_account.id, usd("10.00"), actor=admin)

    # The owner is loaded for every operation, so the snapshot is the name at deposit time.
    assert transaction.client_name == "Ann Jones"


async def test_withdraw_returns_transaction_and_decreases_balance(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    transaction = await bank.withdraw(opened_account.id, usd("30.00"), actor=admin)

    assert transaction.type is TransactionType.WITHDRAWAL
    assert transaction.amount == usd("30.00")
    assert transaction.balance_after == usd("70.00")
    assert transaction.account_id == opened_account.id
    assert transaction.client_id == opened_account.client_id
    assert transaction.client_name == "Ann Smith"
    assert transaction.performed_by == admin.id
    assert transaction.timestamp == FIXED_TIME
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("70.00")


async def test_withdraw_entire_balance_leaves_zero(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    await bank.withdraw(opened_account.id, usd("100.00"), actor=admin)

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("0.00")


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
    admin: User,
) -> None:
    transaction = await operation(bank, opened_account.id, usd("10.00"), actor=admin)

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
    admin: User,
) -> None:
    # The full message: Bank neither wraps nor rewords the domain error.
    with pytest.raises(error, match=re.escape(message)):
        await operation(bank, opened_account.id, money, actor=admin)

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("100.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1  # only the opening deposit


@OPERATIONS
async def test_operation_on_closed_account_raises_and_stores_nothing(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
    admin: User,
) -> None:
    await close_client_of(bank, opened_account)  # pays out the 100.00, then closes

    with pytest.raises(
        AccountClosedError, match=re.escape(f"Account {opened_account.id} is closed")
    ):
        await operation(bank, opened_account.id, usd("10.00"), actor=admin)

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("0.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 2  # the opening deposit and the closing payout


@OPERATIONS
async def test_operation_on_unknown_account_raises_account_not_found(
    bank: Bank, operation: Callable[..., Awaitable[Transaction]], admin: User
) -> None:
    unknown_id = uuid4()

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await operation(bank, unknown_id, usd("10.00"), actor=admin)


# Each call gets (bank, actor, known account ID, unknown account ID) and uses the unknown one.
type _UnknownAccountCall = Callable[[Bank, User, UUID, UUID], Awaitable[Transaction]]


@pytest.mark.parametrize(
    "call",
    [
        lambda bank, actor, _, unknown: bank.deposit(unknown, usd("10.00"), actor=actor),
        lambda bank, actor, _, unknown: bank.withdraw(unknown, usd("10.00"), actor=actor),
        lambda bank, actor, known, unknown: bank.transfer(
            unknown, known, usd("10.00"), actor=actor
        ),
        lambda bank, actor, known, unknown: bank.transfer(
            known, unknown, usd("10.00"), actor=actor
        ),
    ],
    ids=["deposit", "withdraw", "transfer-from-unknown", "transfer-to-unknown"],
)
async def test_operation_on_unknown_account_leaves_no_lock_behind(
    bank: Bank, opened_account: Account, admin: User, call: _UnknownAccountCall
) -> None:
    with pytest.raises(AccountNotFoundError):
        await call(bank, admin, opened_account.id, uuid4())

    # White-box on purpose: the lock registry has no public view, and adding one only for this
    # test would be API for tests (the same stated exception as repr(storage) in CR 05). Locks
    # are never removed, so an unknown ID that got a lock would keep it for good.
    assert not bank._locks


# `operation` is typed Callable[..., ...], so passing a str needs no type: ignore.


@OPERATIONS
async def test_operation_with_string_account_id_raises_type_error(
    bank: Bank,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
    admin: User,
) -> None:
    with pytest.raises(TypeError, match=re.escape("account_id must be a UUID, not str")):
        await operation(bank, str(opened_account.id), usd("10.00"), actor=admin)


@OPERATIONS
async def test_operation_stores_nothing_when_ledger_write_fails(
    bank: Bank,
    storage: InMemoryStorage,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
    admin: User,
) -> None:
    crashing_bank = Bank(new_uow=lambda: CrashingLedgerUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await operation(crashing_bank, opened_account.id, usd("10.00"), actor=admin)

    # The ledger write failed, so the balance change staged in the same unit of work was dropped.
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("100.00")


@OPERATIONS
async def test_operation_stores_no_ledger_entry_when_account_write_fails(
    storage: InMemoryStorage,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
    admin: User,
) -> None:
    crashing_bank = Bank(
        new_uow=lambda: CrashingAccountUpdatesUnitOfWork(storage), clock=fixed_clock
    )

    with pytest.raises(SimulatedCrashError):
        await operation(crashing_bank, opened_account.id, usd("10.00"), actor=admin)

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1  # no entry for a balance change that was never stored


# Concurrency. asyncio.timeout(1) is a hang guard, not a wait: a lock that is never released
# fails the test instead of freezing the suite. A passing test takes milliseconds.


async def test_concurrent_withdrawals_on_one_account_cannot_overdraw(
    bank: Bank, racing_bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, admin: User
) -> None:
    # gather, not a TaskGroup: five failures are expected, and a TaskGroup would cancel the
    # other tasks at the first one. return_exceptions=True collects them as results.
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            *(
                racing_bank.withdraw(opened_account.id, usd("20.00"), actor=admin)
                for _ in range(10)
            ),
            return_exceptions=True,
        )

    assert Counter(type(result) for result in results) == {
        Transaction: 5,
        InsufficientFundsError: 5,
    }
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("0.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    # Catches a lost update on its own: without the lock, the ledger has ten withdrawals.
    assert Counter(transaction.type for transaction in ledger) == {
        TransactionType.DEPOSIT: 1,
        TransactionType.WITHDRAWAL: 5,
    }


async def test_concurrent_deposits_on_one_account_lose_no_update(
    bank: Bank, racing_bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, admin: User
) -> None:
    async with asyncio.timeout(1):
        await asyncio.gather(
            *(racing_bank.deposit(opened_account.id, usd("10.00"), actor=admin) for _ in range(10))
        )

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("200.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 11


async def test_operation_on_another_account_does_not_wait_for_a_locked_account(
    bank: Bank, storage: InMemoryStorage, opened_account: Account, admin: User
) -> None:
    second = await bank.open_account(
        opened_account.client_id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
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
        paused = tg.create_task(gated_bank.withdraw(opened_account.id, usd("10.00"), actor=admin))
        async with asyncio.timeout(1):
            await reached.wait()  # the withdrawal holds the first account's lock, paused
            # The same Bank: a second one would have its own locks and never wait anyway.
            await gated_bank.deposit(second.id, usd("10.00"), actor=admin)
        assert not paused.done()  # it really was still holding the lock
        release.set()

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("90.00")
    assert (await bank.get_account(second.id, actor=admin)).balance == usd("110.00")


# Ownership (CR 11). `customer` is Ann Smith's login: she owns `opened_account`, and
# `opened_other_account` (Ben Jones's) is foreign to her. "Not yours" is "not found".

# Each call gets (bank, actor, account ID, other account ID) and acts on the first account; a
# transfer sends from it to the other one.
type _AccountCall = Callable[[Bank, User, UUID, UUID], Awaitable[object]]

ACCOUNT_CALLS = pytest.mark.parametrize(
    "call",
    [
        lambda bank, actor, account, _: bank.deposit(account, usd("10.00"), actor=actor),
        lambda bank, actor, account, _: bank.withdraw(account, usd("10.00"), actor=actor),
        lambda bank, actor, account, _: bank.get_account(account, actor=actor),
        lambda bank, actor, account, _: bank.statement(account, actor=actor),
        lambda bank, actor, account, other: bank.transfer(
            account, other, usd("10.00"), actor=actor
        ),
    ],
    ids=["deposit", "withdraw", "get_account", "statement", "transfer-sender"],
)


@ACCOUNT_CALLS
async def test_customer_operation_on_foreign_account_raises_account_not_found(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,
    call: _AccountCall,
) -> None:
    foreign_id = opened_other_account.id

    # Exactly the unknown-ID message: nothing tells the account exists.
    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {foreign_id} not found")):
        await call(bank, customer, foreign_id, opened_account.id)

    async with new_uow() as uow:
        foreign_ledger = await uow.transactions.list_by_account(foreign_id)
        own_ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(foreign_ledger) == len(own_ledger) == 1  # only the opening deposits


@ACCOUNT_CALLS
async def test_customer_operation_on_foreign_account_creates_no_lock(
    bank: Bank,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,
    call: _AccountCall,
) -> None:
    with pytest.raises(AccountNotFoundError):
        await call(bank, customer, opened_other_account.id, opened_account.id)

    # White-box, as in test_operation_on_unknown_account_leaves_no_lock_behind: probing foreign
    # IDs must not grow the lock registry, so ownership is checked before any lock is taken.
    assert not bank._locks


@ACCOUNT_CALLS
async def test_customer_operation_on_own_account_succeeds(
    bank: Bank,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,
    call: _AccountCall,
) -> None:
    result = await call(bank, customer, opened_account.id, opened_other_account.id)

    assert result is not None


@ACCOUNT_CALLS
async def test_admin_may_operate_any_account(
    bank: Bank,
    admin: User,
    opened_account: Account,
    opened_other_account: Account,
    call: _AccountCall,
) -> None:
    # The admin owns neither account (an admin has no client).
    result = await call(bank, admin, opened_other_account.id, opened_account.id)

    assert result is not None


@ACCOUNT_CALLS
async def test_inactive_actor_operates_nothing(
    bank: Bank,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,
    call: _AccountCall,
) -> None:
    customer.deactivate()  # the API never gets this far: it rejects the token with a 401

    with pytest.raises(AccountNotFoundError):
        await call(bank, customer, opened_account.id, opened_other_account.id)


@ACCOUNT_CALLS
async def test_operation_with_non_user_actor_raises_type_error(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,
    call: _AccountCall,
) -> None:
    with pytest.raises(TypeError, match=re.escape("actor must be a User, not UUID")):
        await call(bank, customer.id, opened_account.id, opened_other_account.id)  # type: ignore[arg-type]  # runtime guard

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1


async def test_customer_can_transfer_to_another_clients_account(
    bank: Bank,
    admin: User,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,
) -> None:
    await bank.transfer(opened_account.id, opened_other_account.id, usd("30.00"), actor=customer)

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("70.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("130.00")


async def test_foreign_statement_is_not_found_before_bounds_are_checked(
    bank: Bank, customer: User, opened_other_account: Account
) -> None:
    foreign_id = opened_other_account.id

    # A naive bound is invalid, but the ownership check comes first: a 404, never a 422 that
    # would tell the account exists.
    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {foreign_id} not found")):
        await bank.statement(foreign_id, actor=customer, start=datetime(2026, 1, 1))


@OPERATIONS
async def test_deposit_records_the_actor_as_performed_by(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    customer: User,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
) -> None:
    transaction = await operation(bank, opened_account.id, usd("10.00"), actor=customer)

    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert transaction.performed_by == customer.id
    assert ledger[-1].performed_by == customer.id


async def test_transfer_records_the_actor_on_both_entries(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    customer: User,
    opened_account: Account,
    opened_other_account: Account,
) -> None:
    await bank.transfer(opened_account.id, opened_other_account.id, usd("10.00"), actor=customer)

    async with new_uow() as uow:
        outgoing = (await uow.transactions.list_by_account(opened_account.id))[-1]
        incoming = (await uow.transactions.list_by_account(opened_other_account.id))[-1]
    # The receiver's entry too: the sender made it, not the receiver.
    assert outgoing.performed_by == incoming.performed_by == customer.id


async def test_open_account_records_performed_by_on_the_opening_deposit(
    bank: Bank, new_uow: UnitOfWorkFactory, admin: User
) -> None:
    client = await add_client(bank, "Ann Smith")

    account = await bank.open_account(client.id, Currency.USD, usd("100.00"), performed_by=admin.id)

    async with new_uow() as uow:
        [opening] = await uow.transactions.list_by_account(account.id)
    assert opening.performed_by == admin.id


async def test_open_account_with_string_performed_by_raises_type_error(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await add_client(bank, "Ann Smith")

    with pytest.raises(TypeError, match=re.escape("performed_by must be a UUID, not str")):
        await bank.open_account(
            client.id,
            Currency.USD,
            usd("100.00"),
            performed_by=str(TEST_USER_ID),  # type: ignore[arg-type]  # runtime guard
        )

    # Nothing downstream checks performed_by: without Bank's guard, the str would be stored.
    assert await bank.list_accounts(client.id) == []


async def test_create_client_with_string_performed_by_raises_type_error(
    bank: Bank, storage: InMemoryStorage
) -> None:
    with pytest.raises(TypeError, match=re.escape("performed_by must be a UUID, not str")):
        await bank.create_client(
            "Ann Smith",
            username="ann.smith",
            password_hash=TEST_PASSWORD_HASH,
            performed_by=str(TEST_USER_ID),  # type: ignore[arg-type]  # runtime guard
        )

    assert repr(storage) == (
        "InMemoryStorage(clients=0, accounts=0, transactions=0, users=0, idempotency=0, "
        "audit_log=0)"
    )


async def test_rename_client_with_string_performed_by_raises_type_error(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    with pytest.raises(TypeError, match=re.escape("performed_by must be a UUID, not str")):
        await bank.rename_client(
            client.id,
            "Ann Jones",
            performed_by=str(TEST_USER_ID),  # type: ignore[arg-type]  # runtime guard
        )

    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Smith"


# Transfers (CR 07). The sender is `opened_account` (Ann Smith), the receiver
# `opened_other_account` (Ben Jones), both from conftest; both start with 100.00 USD.


async def test_transfer_moves_money_and_returns_outgoing_entry(
    bank: Bank, opened_account: Account, opened_other_account: Account, admin: User
) -> None:
    outgoing = await bank.transfer(
        opened_account.id, opened_other_account.id, usd("30.00"), actor=admin
    )

    assert outgoing.type is TransactionType.TRANSFER_OUT
    assert outgoing.account_id == opened_account.id
    assert outgoing.balance_after == usd("70.00")
    assert outgoing.performed_by == admin.id
    assert outgoing.timestamp == FIXED_TIME
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("70.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("130.00")


async def test_transfer_records_double_entry_in_both_ledgers(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
) -> None:
    outgoing = await bank.transfer(
        opened_account.id,
        opened_other_account.id,
        usd("30.00"),
        actor=admin,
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
    admin: User,
) -> None:
    client = await add_client(bank, "Ben Jones")
    zero = Money(Decimal("0.00"), receiver_currency)
    receiver = await bank.open_account(
        client.id, receiver_currency, zero, performed_by=TEST_USER_ID
    )

    with pytest.raises(error, match=re.escape(message)):
        await bank.transfer(opened_account.id, receiver.id, money, actor=admin, title=title)

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("100.00")
    assert (await bank.get_account(receiver.id, actor=admin)).balance == zero
    async with new_uow() as uow:
        sender_ledger = await uow.transactions.list_by_account(opened_account.id)
        receiver_ledger = await uow.transactions.list_by_account(receiver.id)
    assert len(sender_ledger) == 1  # only the opening deposit
    assert receiver_ledger == []  # a zero opening balance records nothing


async def test_transfer_to_same_account_raises_and_stores_nothing(
    bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, admin: User
) -> None:
    # A hang guard: the same asyncio.Lock taken twice would wait forever (it is not reentrant).
    async with asyncio.timeout(1):
        with pytest.raises(
            SameAccountTransferError,
            match=re.escape(f"Cannot transfer from account {opened_account.id} to itself"),
        ):
            await bank.transfer(opened_account.id, opened_account.id, usd("10.00"), actor=admin)

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("100.00")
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
    admin: User,
) -> None:
    closed, other = {
        "sender": (opened_account, opened_other_account),
        "receiver": (opened_other_account, opened_account),
    }[side]
    await close_client_of(bank, closed)  # pays out the 100.00, then closes

    with pytest.raises(AccountClosedError, match=re.escape(f"Account {closed.id} is closed")):
        await bank.transfer(opened_account.id, opened_other_account.id, usd("10.00"), actor=admin)

    assert (await bank.get_account(closed.id, actor=admin)).balance == usd("0.00")
    assert (await bank.get_account(other.id, actor=admin)).balance == usd("100.00")
    async with new_uow() as uow:
        closed_ledger = await uow.transactions.list_by_account(closed.id)
        other_ledger = await uow.transactions.list_by_account(other.id)
    assert len(closed_ledger) == 2  # the opening deposit and the closing payout
    assert len(other_ledger) == 1


@pytest.mark.parametrize("side", ["sender", "receiver"])
async def test_transfer_with_unknown_account_raises_account_not_found(
    bank: Bank, opened_account: Account, opened_other_account: Account, side: str, admin: User
) -> None:
    unknown_id = uuid4()
    source, target = {
        "sender": (unknown_id, opened_other_account.id),
        "receiver": (opened_account.id, unknown_id),
    }[side]

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await bank.transfer(source, target, usd("10.00"), actor=admin)


@pytest.mark.parametrize("name", ["from_account_id", "to_account_id"])
async def test_transfer_with_string_id_raises_type_error(
    bank: Bank, opened_account: Account, opened_other_account: Account, admin: User, name: str
) -> None:
    valid = {"from_account_id": opened_account.id, "to_account_id": opened_other_account.id}
    arguments = valid | {name: str(valid[name])}
    # Callable[..., ...] lets the test pass a str without a type: ignore.
    transfer: Callable[..., Awaitable[Transaction]] = bank.transfer

    with pytest.raises(TypeError, match=re.escape(f"{name} must be a UUID, not str")):
        await transfer(money=usd("10.00"), actor=admin, **arguments)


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
    admin: User,
) -> None:
    # The fixtures opened both accounts through `bank`, so their writes were not counted.
    writes = WriteCounter(fail_at)
    crashing_bank = Bank(
        new_uow=lambda: CountingUnitOfWork(storage, writes=writes), clock=fixed_clock
    )

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.transfer(
            opened_account.id, opened_other_account.id, usd("10.00"), actor=admin
        )

    # All four writes were staged in one unit of work, so a failure at any of them stores none.
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("100.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("100.00")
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
    admin: User,
) -> None:
    pairs = (
        (opened_account.id, opened_other_account.id),
        (opened_other_account.id, opened_account.id),
    )

    # A hang guard: a deadlock fails the test instead of freezing the suite.
    async with asyncio.timeout(1):
        await asyncio.gather(
            *(
                racing_bank.transfer(source, target, usd("1.00"), actor=admin)
                for _ in range(50)
                for source, target in pairs
            )
        )

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("100.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("100.00")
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
    admin: User,
) -> None:
    deposit_id = {"sender": opened_account.id, "receiver": opened_other_account.id}[deposit_into]

    async with asyncio.timeout(1):
        await asyncio.gather(
            *(
                racing_bank.transfer(
                    opened_account.id,
                    opened_other_account.id,
                    usd("10.00"),
                    actor=admin,
                )
                for _ in range(10)
            ),
            *(racing_bank.deposit(deposit_id, usd("10.00"), actor=admin) for _ in range(10)),
        )

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd(sender_balance)
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd(
        receiver_balance
    )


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
async def dated_account(bank: Bank, dated_bank: Bank, admin: User) -> Account:
    """Ann Smith's USD account with one ledger entry per day.

    Created and opened empty through ``bank`` (fixed clock): admin actions call the clock too,
    for their audit entries (CR 13), so only money operations go through ``dated_bank``.
    Day 0: deposit 100.00; day 1: deposit 50.00; day 2: withdraw 30.00; day 3: deposit 20.00.
    Balance 140.00.
    """
    client = await add_client(bank, "Ann Smith")
    account = await bank.open_account(
        client.id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID
    )
    await dated_bank.deposit(account.id, usd("100.00"), actor=admin)
    await dated_bank.deposit(account.id, usd("50.00"), actor=admin)
    await dated_bank.withdraw(account.id, usd("30.00"), actor=admin)
    await dated_bank.deposit(account.id, usd("20.00"), actor=admin)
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
    bank: Bank, opened_account: Account, admin: User
) -> None:
    deposit = await bank.deposit(opened_account.id, usd("50.00"), actor=admin)
    withdrawal = await bank.withdraw(opened_account.id, usd("30.00"), actor=admin)

    statement = await bank.statement(opened_account.id, actor=admin)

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
    assert (
        statement.closing_balance
        == (await bank.get_account(opened_account.id, actor=admin)).balance
    )


async def test_statement_contains_only_that_accounts_transactions(
    bank: Bank, opened_account: Account, opened_other_account: Account, admin: User
) -> None:
    # Ann also has an EUR account, and Ben sends her money back: neither shows in her USD view.
    eur = await bank.open_account(
        opened_account.client_id,
        Currency.EUR,
        Money(Decimal("50.00"), Currency.EUR),
        performed_by=TEST_USER_ID,
    )
    await bank.transfer(opened_account.id, opened_other_account.id, usd("10.00"), actor=admin)
    await bank.transfer(opened_other_account.id, opened_account.id, usd("5.00"), actor=admin)

    usd_statement = await bank.statement(opened_account.id, actor=admin)
    eur_statement = await bank.statement(eur.id, actor=admin)

    assert {t.account_id for t in usd_statement.transactions} == {opened_account.id}
    assert [t.type for t in usd_statement.transactions] == [
        TransactionType.DEPOSIT,
        TransactionType.TRANSFER_OUT,
        TransactionType.TRANSFER_IN,
    ]
    assert {t.account_id for t in eur_statement.transactions} == {eur.id}
    assert eur_statement.closing_balance == Money(Decimal("50.00"), Currency.EUR)


async def test_statement_of_unknown_account_raises_account_not_found(
    bank: Bank, admin: User
) -> None:
    unknown_id = uuid4()

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await bank.statement(unknown_id, actor=admin)


async def test_statement_of_unknown_account_with_naive_bound_raises_account_not_found(
    bank: Bank,
    admin: User,
) -> None:
    unknown_id = uuid4()

    # Naive on purpose: the account is looked up before the bounds are checked.
    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await bank.statement(unknown_id, start=datetime(2026, 1, 1), actor=admin)


async def test_statement_with_string_account_id_raises_type_error(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    with pytest.raises(TypeError, match=re.escape("account_id must be a UUID, not str")):
        await bank.statement(str(opened_account.id), actor=admin)  # type: ignore[arg-type]  # runtime guard


async def test_statement_reads_in_one_unit_of_work(
    counting_bank: Bank, opened_units: list[InMemoryUnitOfWork], dated_account: Account, admin: User
) -> None:
    # With a start, so both ledger queries (period and earlier entries) run.
    await counting_bank.statement(dated_account.id, start=day(1), actor=admin)

    assert len(opened_units) == 1


async def test_statement_returns_account_period_balances_and_transactions_oldest_first(
    dated_bank: Bank, dated_account: Account, admin: User
) -> None:
    statement = await dated_bank.statement(dated_account.id, start=day(1), actor=admin)

    assert statement.account.id == dated_account.id
    assert statement.start == day(1)
    assert statement.end is None
    assert statement.opening_balance == usd("100.00")
    assert [t.timestamp for t in statement.transactions] == [day(1), day(2), day(3)]
    assert statement.total_in == usd("70.00")
    assert statement.total_out == usd("30.00")
    assert statement.closing_balance == usd("140.00")


async def test_statement_with_range_includes_start_and_excludes_end(
    dated_bank: Bank, dated_account: Account, admin: User
) -> None:
    statement = await dated_bank.statement(dated_account.id, start=day(1), end=day(3), actor=admin)

    # Half-open [day 1, day 3): the day 3 deposit, exactly at `end`, is left out.
    assert [t.timestamp for t in statement.transactions] == [day(1), day(2)]
    assert statement.closing_balance == usd("120.00")


# `start` sits exactly on an entry's timestamp: that entry is in the period, so it must not
# also be counted in the opening balance.
@pytest.mark.parametrize(
    ("start_day", "opening"), [(1, "100.00"), (3, "120.00")], ids=["day_1", "day_3"]
)
async def test_statement_opening_balance_sums_entries_before_start(
    dated_bank: Bank, dated_account: Account, start_day: int, opening: str, admin: User
) -> None:
    statement = await dated_bank.statement(dated_account.id, start=day(start_day), actor=admin)

    assert statement.opening_balance == usd(opening)


async def test_statement_closing_equals_opening_plus_in_minus_out(
    dated_bank: Bank, dated_account: Account, admin: User
) -> None:
    partner = await add_client(dated_bank, "Ben Jones")
    partner_account = await dated_bank.open_account(
        partner.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    await dated_bank.transfer(dated_account.id, partner_account.id, usd("10.00"), actor=admin)
    await dated_bank.transfer(partner_account.id, dated_account.id, usd("5.00"), actor=admin)

    statement = await dated_bank.statement(dated_account.id, start=day(2), actor=admin)

    assert statement.closing_balance == (
        statement.opening_balance + statement.total_in - statement.total_out
    )
    # Account computes its balance on its own: this also catches a type counted the wrong way.
    assert (
        statement.closing_balance
        == (await dated_bank.get_account(dated_account.id, actor=admin)).balance
    )


async def test_statement_stores_bounds_in_utc(
    dated_bank: Bank, dated_account: Account, admin: User
) -> None:
    utc_plus_2 = timezone(timedelta(hours=2))

    statement = await dated_bank.statement(
        dated_account.id,
        start=day(1).astimezone(utc_plus_2),
        end=day(3).astimezone(utc_plus_2),
        actor=admin,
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
    admin: User,
) -> None:
    with pytest.raises(error, match=re.escape(message)):
        await bank.statement(opened_account.id, start=start, end=end, actor=admin)


# Balances report (CR 08).


async def test_balances_report_lists_every_client_with_accounts_in_order(bank: Bank) -> None:
    ann = await add_client(bank, "Ann Smith")
    ben = await add_client(bank, "Ben Jones")  # no accounts: still in the report
    usd_account = await bank.open_account(
        ann.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    eur_account = await bank.open_account(
        ann.id, Currency.EUR, Money(Decimal("50.00"), Currency.EUR), performed_by=TEST_USER_ID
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
    bank: Bank, opened_account: Account, opened_other_account: Account, admin: User
) -> None:
    await bank.open_account(
        opened_account.client_id,
        Currency.EUR,
        Money(Decimal("50.00"), Currency.EUR),
        performed_by=TEST_USER_ID,
    )
    await bank.deposit(opened_other_account.id, usd("25.50"), actor=admin)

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
    client = await add_client(bank, "Ann Smith")
    await add_client(bank, "Ben Jones")
    await bank.open_account(client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID)

    await counting_bank.balances_report()

    assert len(opened_units) == 1


# Idempotency keys (CR 12). A keyed money operation is remembered per (user, key) for 24 hours:
# a retry with the same request gets the original transaction back, and no money moves again.

KEY: Final = "key-1"


async def ledger_of(new_uow: UnitOfWorkFactory, account_id: UUID) -> list[Transaction]:
    """The account's committed ledger entries, read through a plain unit of work."""
    async with new_uow() as uow:
        return await uow.transactions.list_by_account(account_id)


@OPERATIONS
async def test_retry_with_same_key_returns_original_without_moving_money(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
    admin: User,
) -> None:
    original = await operation(
        bank, opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )
    balance = (await bank.get_account(opened_account.id, actor=admin)).balance

    retry = await operation(bank, opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    assert retry == original  # the very ledger entry: same ID, amount, balance_after, ...
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == balance
    assert len(await ledger_of(new_uow, opened_account.id)) == 2  # the opening deposit + one


@pytest.mark.parametrize("amount", ["10.5", "10.50"], ids=["one-decimal", "two-decimals"])
async def test_retry_with_amount_written_differently_replays(
    bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, admin: User, amount: str
) -> None:
    original = await bank.deposit(opened_account.id, usd("10.50"), actor=admin, idempotency_key=KEY)

    # Money treats 10.5 and 10.50 as equal, so the fingerprint does too.
    retry = await bank.deposit(opened_account.id, usd(amount), actor=admin, idempotency_key=KEY)

    assert retry == original
    assert len(await ledger_of(new_uow, opened_account.id)) == 2


async def test_same_key_for_a_different_operation_raises_reused(
    bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, admin: User
) -> None:
    await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    with pytest.raises(
        IdempotencyKeyReusedError,
        match=re.escape("This idempotency key was already used for a different request"),
    ):
        await bank.withdraw(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("110.00")
    assert len(await ledger_of(new_uow, opened_account.id)) == 2


async def test_same_key_for_a_different_account_raises_reused(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
) -> None:
    await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    with pytest.raises(IdempotencyKeyReusedError):
        await bank.deposit(opened_other_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    assert len(await ledger_of(new_uow, opened_other_account.id)) == 1


@pytest.mark.parametrize(
    "money",
    [usd("10.01"), Money(Decimal("10.00"), Currency.EUR)],
    ids=["other-amount", "other-currency"],
)
async def test_same_key_with_different_money_raises_reused(
    bank: Bank, opened_account: Account, admin: User, money: Money
) -> None:
    await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    # Reused, not CurrencyMismatchError: the record is checked before the domain rules.
    with pytest.raises(IdempotencyKeyReusedError):
        await bank.deposit(opened_account.id, money, actor=admin, idempotency_key=KEY)


async def test_same_key_from_two_users_performs_both_operations(
    bank: Bank, opened_account: Account, admin: User, customer: User
) -> None:
    by_admin = await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    by_customer = await bank.deposit(
        opened_account.id, usd("10.00"), actor=customer, idempotency_key=KEY
    )

    assert by_customer.id != by_admin.id
    assert by_customer.performed_by == customer.id
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("120.00")


async def test_failed_operation_is_not_remembered(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    with pytest.raises(InsufficientFundsError):
        await bank.withdraw(opened_account.id, usd("150.00"), actor=admin, idempotency_key=KEY)
    await bank.deposit(opened_account.id, usd("50.00"), actor=admin)

    # The failure stored nothing, so the retry runs again, and now succeeds.
    retry = await bank.withdraw(opened_account.id, usd("150.00"), actor=admin, idempotency_key=KEY)

    assert retry.balance_after == usd("0.00")


async def test_keyed_retry_after_a_failure_with_another_body_is_not_reused(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    with pytest.raises(InsufficientFundsError):
        await bank.withdraw(opened_account.id, usd("150.00"), actor=admin, idempotency_key=KEY)

    # Nothing was remembered, so the key is still free for any request.
    transaction = await bank.withdraw(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )

    assert transaction.balance_after == usd("90.00")


# Expiry: a record lives for 24 hours from its transaction's timestamp, measured with the Bank's
# clock. `settable_bank` uses a clock the test moves by assigning `clock.now`.


@pytest.fixture
def clock() -> SettableClock:
    return SettableClock(FIXED_TIME)


@pytest.fixture
def settable_bank(new_uow: UnitOfWorkFactory, clock: SettableClock) -> Bank:
    """A Bank over the test's ``storage`` whose clock the test can move."""
    return Bank(new_uow=new_uow, clock=clock)


async def test_retry_just_before_24_hours_returns_original_transaction(
    settable_bank: Bank,
    new_uow: UnitOfWorkFactory,
    clock: SettableClock,
    opened_account: Account,
    admin: User,
) -> None:
    original = await settable_bank.deposit(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )
    clock.now = FIXED_TIME + IDEMPOTENCY_KEY_TTL - timedelta(microseconds=1)

    retry = await settable_bank.deposit(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )

    assert retry == original
    assert len(await ledger_of(new_uow, opened_account.id)) == 2


async def test_retry_at_24_hours_performs_the_operation_again(
    settable_bank: Bank,
    new_uow: UnitOfWorkFactory,
    clock: SettableClock,
    opened_account: Account,
    admin: User,
) -> None:
    original = await settable_bank.deposit(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )
    clock.now = FIXED_TIME + IDEMPOTENCY_KEY_TTL  # exactly 24 hours: the key is forgotten

    again = await settable_bank.deposit(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )
    replay_of_again = await settable_bank.deposit(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )

    assert again.id != original.id
    assert again.timestamp == FIXED_TIME + IDEMPOTENCY_KEY_TTL
    assert replay_of_again == again  # the expired record was overwritten by the new one
    assert len(await ledger_of(new_uow, opened_account.id)) == 3


async def test_expired_key_may_be_used_for_a_different_request(
    settable_bank: Bank, clock: SettableClock, opened_account: Account, admin: User
) -> None:
    await settable_bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
    clock.now = FIXED_TIME + IDEMPOTENCY_KEY_TTL

    withdrawal = await settable_bank.withdraw(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )

    assert withdrawal.type is TransactionType.WITHDRAWAL


# Atomicity: the record is staged in the operation's own unit of work, so the money and the
# record are stored together or not at all.


class CrashingIdempotencyRecords:
    """An IdempotencyRepository that stages the record, then fails (reads work normally)."""

    def __init__(self, inner: IdempotencyRepository) -> None:
        self._inner: Final = inner

    async def get(self, user_id: UUID, key: str) -> IdempotencyRecord | None:
        return await self._inner.get(user_id, key)

    async def save(self, record: IdempotencyRecord) -> None:
        # Staged first, like CrashingAccountUpdates: the test can then see it was discarded.
        await self._inner.save(record)
        raise SimulatedCrashError


class CrashingIdempotencyUnitOfWork(InMemoryUnitOfWork):
    """Raises when Bank saves the idempotency record: after the money writes were staged."""

    @property
    @override
    def idempotency(self) -> IdempotencyRepository:  # Protocol type: mypy checks the fake
        return CrashingIdempotencyRecords(super().idempotency)


# Each call gets (bank, actor, account ID, other account ID); a transfer sends to the other one.
KEYED_MONEY_CALLS = pytest.mark.parametrize(
    "call",
    [
        lambda bank, actor, account, _: bank.deposit(
            account, usd("10.00"), actor=actor, idempotency_key=KEY
        ),
        lambda bank, actor, account, _: bank.withdraw(
            account, usd("10.00"), actor=actor, idempotency_key=KEY
        ),
        lambda bank, actor, account, other: bank.transfer(
            account, other, usd("10.00"), actor=actor, idempotency_key=KEY
        ),
    ],
    ids=["deposit", "withdraw", "transfer"],
)


@KEYED_MONEY_CALLS
async def test_crash_while_saving_the_record_moves_no_money(
    bank: Bank,
    storage: InMemoryStorage,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
    call: _AccountCall,
) -> None:
    crashing_bank = Bank(new_uow=lambda: CrashingIdempotencyUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await call(crashing_bank, admin, opened_account.id, opened_other_account.id)

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("100.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("100.00")
    assert len(await ledger_of(new_uow, opened_account.id)) == 1
    assert len(await ledger_of(new_uow, opened_other_account.id)) == 1
    async with new_uow() as uow:
        assert await uow.idempotency.get(admin.id, KEY) is None


# The keyed guards. A key is optional in Bank (None: not idempotent), but a given key must be
# well-formed, and keyed calls check money's type before the lookup: the fingerprint reads it.


@pytest.mark.parametrize(
    "key", ["", "a b", "klucz-ż", "x" * 256], ids=["empty", "space", "non-ascii", "too-long"]
)
@OPERATIONS
async def test_keyed_operation_with_malformed_idempotency_key_raises_value_error(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
    admin: User,
    key: str,
) -> None:
    # "" is malformed, not "no key": only None means no key (`is not None`, not truthiness).
    with pytest.raises(
        ValueError,
        match=re.escape("idempotency_key must be 1 to 255 visible ASCII characters (no spaces)"),
    ):
        await operation(bank, opened_account.id, usd("10.00"), actor=admin, idempotency_key=key)

    assert len(await ledger_of(new_uow, opened_account.id)) == 1


@OPERATIONS
async def test_keyed_operation_with_non_str_idempotency_key_raises_type_error(
    bank: Bank,
    opened_account: Account,
    operation: Callable[..., Awaitable[Transaction]],
    admin: User,
) -> None:
    with pytest.raises(TypeError, match=re.escape("idempotency_key must be a str, not int")):
        await operation(bank, opened_account.id, usd("10.00"), actor=admin, idempotency_key=5)


async def test_keyed_operation_with_malformed_key_raises_before_lookup(
    bank: Bank, admin: User
) -> None:
    with pytest.raises(ValueError, match=re.escape("idempotency_key must be")):
        await bank.deposit(uuid4(), usd("10.00"), actor=admin, idempotency_key="a b")


async def test_keyed_deposit_with_non_money_raises_type_error_before_lookup(
    bank: Bank, admin: User
) -> None:
    # Keyed calls fingerprint the money, so its type is checked before the account lookup.
    deposit: Callable[..., Awaitable[Transaction]] = bank.deposit

    with pytest.raises(TypeError, match=re.escape("Account operations take Money, not str")):
        await deposit(uuid4(), "10.00", actor=admin, idempotency_key=KEY)


async def test_unkeyed_deposit_with_non_money_and_unknown_account_raises_account_not_found(
    bank: Bank, admin: User
) -> None:
    # Without a key, CR 05's order is kept exactly: the account is looked up first.
    deposit: Callable[..., Awaitable[Transaction]] = bank.deposit
    unknown_id = uuid4()

    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {unknown_id} not found")):
        await deposit(unknown_id, "10.00", actor=admin)


# Concurrency (the claim). A keyed operation claims (user, key) before taking account locks and
# releases it only after the commit. A second request with a claimed key is rejected at once
# with IdempotencyKeyInUseError (409): nothing waits, so nothing can deadlock.


async def test_request_while_same_key_is_in_flight_raises_in_use(
    bank: Bank, storage: InMemoryStorage, opened_account: Account, admin: User
) -> None:
    reached = asyncio.Event()
    release = asyncio.Event()
    # The first deposit gets a plain unit (its access check) and then the gate (its locked
    # unit). The second gets a plain unit for its access check and is rejected at the claim.
    units = iter(
        [
            InMemoryUnitOfWork(storage),
            GatedUnitOfWork(storage, reached=reached, release=release),
            InMemoryUnitOfWork(storage),
        ]
    )
    gated_bank = Bank(new_uow=lambda: next(units), clock=fixed_clock)

    async with asyncio.TaskGroup() as tg:
        first = tg.create_task(
            gated_bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
        )
        async with asyncio.timeout(1):
            await reached.wait()  # the first deposit is paused before its commit
            with pytest.raises(
                IdempotencyKeyInUseError,
                match=re.escape(
                    "A request with this idempotency key is still in progress; retry later"
                ),
            ):
                await gated_bank.deposit(
                    opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
                )
        release.set()

    # Once the first one finished, a retry gets the definitive answer: the replay.
    retry = await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
    assert retry == first.result()
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("110.00")


async def test_concurrent_requests_with_one_key_move_money_once(
    bank: Bank, racing_bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, admin: User
) -> None:
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            *(
                racing_bank.deposit(
                    opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
                )
                for _ in range(10)
            ),
            return_exceptions=True,
        )

    # Exact, because racing_bank's interleaving is deterministic: every task passes its access
    # check before the first one commits, so the other nine find the key claimed.
    assert Counter(type(result) for result in results) == {
        Transaction: 1,
        IdempotencyKeyInUseError: 9,
    }
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("110.00")
    assert len(await ledger_of(new_uow, opened_account.id)) == 2


async def test_concurrent_requests_with_one_key_on_different_accounts_move_money_once(
    bank: Bank,
    racing_bank: Bank,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
) -> None:
    # Different accounts take different locks: only the claim stops both from missing the
    # record (neither is committed when the other looks it up).
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            racing_bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY),
            racing_bank.deposit(
                opened_other_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
            ),
            return_exceptions=True,
        )

    assert Counter(type(result) for result in results) == {
        Transaction: 1,
        IdempotencyKeyInUseError: 1,
    }
    first = await bank.get_account(opened_account.id, actor=admin)
    second = await bank.get_account(opened_other_account.id, actor=admin)
    assert first.balance + second.balance == usd("210.00")


async def test_key_is_free_again_after_a_failed_request(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    with pytest.raises(InsufficientFundsError):
        await bank.withdraw(opened_account.id, usd("150.00"), actor=admin, idempotency_key=KEY)

    # Not IdempotencyKeyInUseError: the claim was released although the request failed.
    transaction = await bank.deposit(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )

    assert transaction.balance_after == usd("110.00")


async def test_key_is_free_again_after_a_cancelled_request(
    bank: Bank, storage: InMemoryStorage, opened_account: Account, admin: User
) -> None:
    reached = asyncio.Event()
    release = asyncio.Event()  # never set: the first deposit is cancelled while it waits
    units = iter(
        [
            InMemoryUnitOfWork(storage),
            GatedUnitOfWork(storage, reached=reached, release=release),
            InMemoryUnitOfWork(storage),
            InMemoryUnitOfWork(storage),
        ]
    )
    gated_bank = Bank(new_uow=lambda: next(units), clock=fixed_clock)
    first = asyncio.create_task(
        gated_bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
    )
    async with asyncio.timeout(1):
        await reached.wait()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first

    # The same Bank: its claim set is the one the cancelled request used.
    transaction = await gated_bank.deposit(
        opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
    )

    assert transaction.balance_after == usd("110.00")  # the cancelled deposit stored nothing


async def test_held_key_does_not_block_other_keys_or_users(
    bank: Bank,
    storage: InMemoryStorage,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
    customer: User,
) -> None:
    reached = asyncio.Event()
    release = asyncio.Event()
    # The admin's paused deposit on Ben's account, then two calls of two units each.
    units = iter(
        [
            InMemoryUnitOfWork(storage),
            GatedUnitOfWork(storage, reached=reached, release=release),
            *(InMemoryUnitOfWork(storage) for _ in range(4)),
        ]
    )
    gated_bank = Bank(new_uow=lambda: next(units), clock=fixed_clock)

    async with asyncio.TaskGroup() as tg:
        paused = tg.create_task(
            gated_bank.deposit(
                opened_other_account.id, usd("10.00"), actor=admin, idempotency_key=KEY
            )
        )
        async with asyncio.timeout(1):
            await reached.wait()
            # The same user with another key, and another user with the same key.
            await gated_bank.deposit(
                opened_account.id, usd("10.00"), actor=admin, idempotency_key="key-2"
            )
            await gated_bank.deposit(
                opened_account.id, usd("10.00"), actor=customer, idempotency_key=KEY
            )
        assert not paused.done()  # it really was still holding the claim
        release.set()

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("120.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("110.00")


# Keyed transfers. The fingerprint holds both account IDs, the money and the title as the
# domain stores it (stripped). A replay returns the sender's TRANSFER_OUT, never the TRANSFER_IN.


async def test_transfer_retry_with_same_key_returns_original_without_moving_money(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
) -> None:
    original = await bank.transfer(
        opened_account.id,
        opened_other_account.id,
        usd("30.00"),
        actor=admin,
        title="Rent",
        idempotency_key=KEY,
    )

    retry = await bank.transfer(
        opened_account.id,
        opened_other_account.id,
        usd("30.00"),
        actor=admin,
        title="Rent",
        idempotency_key=KEY,
    )

    assert retry == original
    assert retry.type is TransactionType.TRANSFER_OUT
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("70.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("130.00")
    assert len(await ledger_of(new_uow, opened_other_account.id)) == 2


async def test_transfer_retry_with_title_spaced_differently_replays(
    bank: Bank, opened_account: Account, opened_other_account: Account, admin: User
) -> None:
    original = await bank.transfer(
        opened_account.id,
        opened_other_account.id,
        usd("30.00"),
        actor=admin,
        title=" Rent ",
        idempotency_key=KEY,
    )

    # The domain stores both titles as "Rent", so they are the same request.
    retry = await bank.transfer(
        opened_account.id,
        opened_other_account.id,
        usd("30.00"),
        actor=admin,
        title="Rent",
        idempotency_key=KEY,
    )

    assert retry == original


@pytest.mark.parametrize("title", ["Rent for May", None], ids=["other-title", "no-title"])
async def test_transfer_with_same_key_and_different_title_raises_reused(
    bank: Bank,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
    title: str | None,
) -> None:
    await bank.transfer(
        opened_account.id,
        opened_other_account.id,
        usd("30.00"),
        actor=admin,
        title="Rent",
        idempotency_key=KEY,
    )

    with pytest.raises(IdempotencyKeyReusedError):
        await bank.transfer(
            opened_account.id,
            opened_other_account.id,
            usd("30.00"),
            actor=admin,
            title=title,
            idempotency_key=KEY,
        )

    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("70.00")


async def test_transfer_with_same_key_and_swapped_accounts_raises_reused(
    bank: Bank, opened_account: Account, opened_other_account: Account, admin: User
) -> None:
    await bank.transfer(
        opened_account.id, opened_other_account.id, usd("30.00"), actor=admin, idempotency_key=KEY
    )

    with pytest.raises(IdempotencyKeyReusedError):
        await bank.transfer(
            opened_other_account.id,
            opened_account.id,
            usd("30.00"),
            actor=admin,
            idempotency_key=KEY,
        )


async def test_keyed_transfer_with_bytes_title_raises_type_error_naming_the_title(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
) -> None:
    # Callable[..., ...] lets the test pass bytes without a type: ignore.
    transfer: Callable[..., Awaitable[Transaction]] = bank.transfer

    # The domain's own message, not json's "not JSON serializable" from the fingerprint.
    with pytest.raises(TypeError, match=re.escape("title must be a str or None, not bytes")):
        await transfer(
            opened_account.id,
            opened_other_account.id,
            usd("10.00"),
            actor=admin,
            title=b"Rent",
            idempotency_key=KEY,
        )

    assert len(await ledger_of(new_uow, opened_account.id)) == 1


async def test_keyed_transfer_with_malformed_key_raises_value_error(
    bank: Bank, opened_account: Account, opened_other_account: Account, admin: User
) -> None:
    with pytest.raises(ValueError, match=re.escape("idempotency_key must be")):
        await bank.transfer(
            opened_account.id,
            opened_other_account.id,
            usd("10.00"),
            actor=admin,
            idempotency_key="",
        )


async def test_keyed_transfer_with_non_money_raises_type_error_before_lookup(
    bank: Bank, admin: User
) -> None:
    transfer: Callable[..., Awaitable[Transaction]] = bank.transfer

    with pytest.raises(TypeError, match=re.escape("Account operations take Money, not str")):
        await transfer(uuid4(), uuid4(), "10.00", actor=admin, idempotency_key=KEY)


async def test_keyed_transfer_to_the_same_account_still_raises_same_account_first(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    transfer: Callable[..., Awaitable[Transaction]] = bank.transfer

    # Neither the str money nor the malformed key is reported: the same-account check is first.
    with pytest.raises(SameAccountTransferError):
        await transfer(
            opened_account.id, opened_account.id, "10.00", actor=admin, idempotency_key="a b"
        )


async def test_concurrent_transfers_with_one_key_move_money_once(
    bank: Bank,
    racing_bank: Bank,
    opened_account: Account,
    opened_other_account: Account,
    admin: User,
) -> None:
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            *(
                racing_bank.transfer(
                    opened_account.id,
                    opened_other_account.id,
                    usd("10.00"),
                    actor=admin,
                    idempotency_key=KEY,
                )
                for _ in range(10)
            ),
            return_exceptions=True,
        )

    assert Counter(type(result) for result in results) == {
        Transaction: 1,
        IdempotencyKeyInUseError: 9,
    }
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("90.00")
    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("110.00")


# The audit log (CR 13). Each admin action stages its entry in its own unit of work, so the
# action and the entry are stored together or not at all. Entries made by the arrangement
# (add_client logs CLIENT_CREATED) are part of what the tests expect.


async def audit_entries(new_uow: UnitOfWorkFactory) -> list[AuditEntry]:
    """The committed audit log, newest first (all of it: these tests store only a few)."""
    async with new_uow() as uow:
        return await uow.audit_log.list_newest_first(limit=AUDIT_LOG_MAX_LIMIT, offset=0)


async def test_create_client_logs_client_created_with_the_login_id(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await add_client(bank, "Ann Smith", username="ann.smith")

    [entry] = await audit_entries(new_uow)
    user = await bank.get_user_by_username("ann.smith")
    assert entry.action is AuditAction.CLIENT_CREATED
    assert entry.target_id == client.id
    assert entry.performed_by == TEST_USER_ID
    assert entry.details == {"user_id": str(user.id)}


async def test_rename_client_logs_client_renamed(bank: Bank, new_uow: UnitOfWorkFactory) -> None:
    client = await add_client(bank, "Ann Smith")

    await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)

    renamed, created = await audit_entries(new_uow)  # equal times: the later-stored first
    assert renamed.action is AuditAction.CLIENT_RENAMED
    assert renamed.target_id == client.id
    assert renamed.performed_by == TEST_USER_ID
    assert renamed.details == {}  # no old or new name: the log holds no personal data
    assert created.action is AuditAction.CLIENT_CREATED


async def test_open_account_logs_account_opened_with_client_and_currency(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    client = await add_client(bank, "Ann Smith")

    account = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )

    opened, _ = await audit_entries(new_uow)
    assert opened.action is AuditAction.ACCOUNT_OPENED
    assert opened.target_id == account.id
    assert opened.performed_by == TEST_USER_ID
    # No initial balance: the opening DEPOSIT is a money operation, already in the ledger.
    assert opened.details == {"client_id": str(client.id), "currency": "USD"}


async def test_audit_entry_records_performed_by_and_the_bank_clock(
    settable_bank: Bank, clock: SettableClock, new_uow: UnitOfWorkFactory
) -> None:
    admin_id = uuid4()
    clock.now = FIXED_TIME + timedelta(days=3)

    await settable_bank.create_client(
        "Ann Smith",
        username="ann.smith",
        password_hash=TEST_PASSWORD_HASH,
        performed_by=admin_id,
    )

    [entry] = await audit_entries(new_uow)
    assert entry.performed_by == admin_id
    assert entry.timestamp == FIXED_TIME + timedelta(days=3)


# Atomicity, the audit write fails: the action staged before it is discarded too. This catches
# a Bank that logs in a second unit of work *after* the action's.


async def test_create_client_stores_nothing_when_audit_write_fails(
    storage: InMemoryStorage,
) -> None:
    crashing_bank = Bank(new_uow=lambda: CrashingAuditLogUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await add_client(crashing_bank, "Ann Smith")

    assert repr(storage) == (
        "InMemoryStorage(clients=0, accounts=0, transactions=0, users=0, idempotency=0, "
        "audit_log=0)"
    )


async def test_rename_client_keeps_old_name_when_audit_write_fails(
    bank: Bank, storage: InMemoryStorage
) -> None:
    client = await add_client(bank, "Ann Smith")
    crashing_bank = Bank(new_uow=lambda: CrashingAuditLogUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)

    loaded = await bank.get_client(client.id)
    assert loaded.name == "Ann Smith"


async def test_open_account_stores_nothing_when_audit_write_fails(
    bank: Bank, storage: InMemoryStorage
) -> None:
    client = await add_client(bank, "Ann Smith")
    crashing_bank = Bank(new_uow=lambda: CrashingAuditLogUnitOfWork(storage), clock=fixed_clock)

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.open_account(
            client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
        )

    # No account and no opening deposit; the one entry is add_client's CLIENT_CREATED.
    assert repr(storage) == (
        "InMemoryStorage(clients=1, accounts=0, transactions=0, users=1, idempotency=0, "
        "audit_log=1)"
    )


# Atomicity, the action's own write fails: no entry is stored. This catches a Bank that logs in
# a second unit of work *before* the action's. (create_client and open_account have these tests
# above: test_create_client_stores_nothing_when_a_write_fails and
# test_open_account_stores_no_opening_deposit_when_account_write_fails.)


async def test_rename_client_logs_nothing_when_client_update_fails(
    bank: Bank, storage: InMemoryStorage
) -> None:
    client = await add_client(bank, "Ann Smith")
    crashing_bank = Bank(
        new_uow=lambda: CrashingClientUpdatesUnitOfWork(storage), clock=fixed_clock
    )

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)

    # The one entry is add_client's CLIENT_CREATED.
    assert repr(storage) == (
        "InMemoryStorage(clients=1, accounts=0, transactions=0, users=1, idempotency=0, "
        "audit_log=1)"
    )


# A rejected action raises before its unit of work commits, so its entry is discarded with it.
type _AdminAction = Callable[[Bank, Client], Awaitable[object]]


@pytest.mark.parametrize(
    ("action", "error"),
    [
        (lambda bank, _: add_client(bank, "   "), InvalidClientNameError),
        (lambda bank, _: add_client(bank, "Ann Jones", username="ann.smith"), UsernameTakenError),
        (
            lambda bank, client: bank.rename_client(client.id, "", performed_by=TEST_USER_ID),
            InvalidClientNameError,
        ),
        (
            lambda bank, _: bank.rename_client(UNKNOWN_ID, "Ann Jones", performed_by=TEST_USER_ID),
            ClientNotFoundError,
        ),
        (
            lambda bank, _: bank.open_account(
                UNKNOWN_ID, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID
            ),
            ClientNotFoundError,
        ),
        (
            lambda bank, client: bank.open_account(
                client.id, Currency.USD, usd("-1.00"), performed_by=TEST_USER_ID
            ),
            InvalidAmountError,
        ),
        (
            lambda bank, client: bank.anonymise_client(client.id, performed_by=TEST_USER_ID),
            ClientNotClosedError,
        ),
    ],
    ids=[
        "create-invalid-name",
        "create-taken-username",
        "rename-invalid-name",
        "rename-unknown-client",
        "open-unknown-client",
        "open-negative-balance",
        "anonymise-active-client",
    ],
)
async def test_rejected_admin_action_logs_nothing(
    bank: Bank, new_uow: UnitOfWorkFactory, action: _AdminAction, error: type[Exception]
) -> None:
    client = await add_client(bank, "Ann Smith", username="ann.smith")

    with pytest.raises(error):
        await action(bank, client)

    [entry] = await audit_entries(new_uow)  # only the arrangement's own entry
    assert entry.action is AuditAction.CLIENT_CREATED


async def test_concurrent_admin_actions_lose_no_audit_entry(
    bank: Bank, racing_bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    clients = [await add_client(bank, f"Ann Smith {n}") for n in range(10)]

    # racing_bank pauses before each commit. Ten different clients, so ten different client
    # locks (CR 14): all ten renames are in flight at once. Renaming one client ten times would
    # now run one rename after another, and the test could no longer catch a lost audit append.
    await asyncio.gather(
        *(racing_bank.rename_client(c.id, "Ben Jones", performed_by=TEST_USER_ID) for c in clients)
    )

    entries = await audit_entries(new_uow)
    assert Counter(entry.action for entry in entries) == {
        AuditAction.CLIENT_CREATED: 10,
        AuditAction.CLIENT_RENAMED: 10,
    }


@pytest.mark.parametrize("personal", ["Ann Smith", "Ann Jones", "ann.smith"])
async def test_audit_log_holds_no_personal_data(bank: Bank, personal: str) -> None:
    # The log is strictly append-only, so a hard close (CR 15) can't erase a name from it. The
    # page's generated repr includes every entry's repr, and so every details value.
    client = await add_client(bank, "Ann Smith", username="ann.smith")
    await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)
    # CR 14: closing pays out money and disables the login; neither name nor username is logged.
    await bank.open_account(client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID)
    await bank.close_client(client.id, performed_by=TEST_USER_ID)
    # CR 15: anonymising logs the deleted login's ID, never its username.
    await bank.anonymise_client(client.id, performed_by=TEST_USER_ID)

    page = await bank.audit_log()

    # CLIENT_CREATED, CLIENT_RENAMED, ACCOUNT_OPENED, ACCOUNT_CLOSED, CLIENT_CLOSED and
    # CLIENT_ANONYMISED
    assert page.total == 6
    assert personal not in repr(page)


async def test_money_operations_add_no_audit_entries(
    bank: Bank, opened_account: Account, opened_other_account: Account, admin: User
) -> None:
    before = await bank.audit_log()  # two CLIENT_CREATED and two ACCOUNT_OPENED

    await bank.deposit(opened_account.id, usd("10.00"), actor=admin)
    await bank.withdraw(opened_account.id, usd("10.00"), actor=admin)
    await bank.transfer(opened_account.id, opened_other_account.id, usd("10.00"), actor=admin)

    after = await bank.audit_log()
    assert before.total == 4
    assert after == before  # the ledger records money operations, with performed_by


# Reading the log: Bank.audit_log() returns one page, newest first, with the total.


async def add_three_entries(bank: Bank, clock: SettableClock) -> None:
    """CLIENT_CREATED at hour 1, ACCOUNT_OPENED at hour 2, CLIENT_RENAMED at hour 3."""
    clock.now = FIXED_TIME + timedelta(hours=1)
    client = await add_client(bank, "Ann Smith")
    clock.now = FIXED_TIME + timedelta(hours=2)
    await bank.open_account(client.id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID)
    clock.now = FIXED_TIME + timedelta(hours=3)
    await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)


async def test_audit_log_lists_entries_newest_first(
    settable_bank: Bank, clock: SettableClock
) -> None:
    await add_three_entries(settable_bank, clock)

    page = await settable_bank.audit_log()

    assert [entry.action for entry in page.entries] == [
        AuditAction.CLIENT_RENAMED,
        AuditAction.ACCOUNT_OPENED,
        AuditAction.CLIENT_CREATED,
    ]
    assert [entry.timestamp for entry in page.entries] == [
        FIXED_TIME + timedelta(hours=3),
        FIXED_TIME + timedelta(hours=2),
        FIXED_TIME + timedelta(hours=1),
    ]


async def test_audit_log_pages_with_limit_and_offset(
    settable_bank: Bank, clock: SettableClock
) -> None:
    await add_three_entries(settable_bank, clock)

    page = await settable_bank.audit_log(limit=1, offset=1)

    assert [entry.action for entry in page.entries] == [AuditAction.ACCOUNT_OPENED]
    assert page.limit == 1
    assert page.offset == 1


async def test_audit_log_total_counts_every_entry(
    settable_bank: Bank, clock: SettableClock
) -> None:
    await add_three_entries(settable_bank, clock)

    page = await settable_bank.audit_log(limit=2)

    assert len(page.entries) == 2
    assert page.total == 3  # the whole log, not the page


async def test_audit_log_of_a_new_bank_is_empty(bank: Bank) -> None:
    page = await bank.audit_log()

    assert page == AuditLogPage(entries=(), total=0, limit=50, offset=0)


@pytest.mark.parametrize(
    ("page", "error", "message"),
    [
        ({"limit": 0}, ValueError, "limit must be between 1 and 100, got 0"),
        ({"limit": 101}, ValueError, "limit must be between 1 and 100, got 101"),
        ({"limit": True}, TypeError, "limit must be an int, not bool"),
        ({"limit": "5"}, TypeError, "limit must be an int, not str"),
        ({"offset": -1}, ValueError, "offset must not be negative, got -1"),
        ({"offset": 1.0}, TypeError, "offset must be an int, not float"),
    ],
    ids=["limit-0", "limit-101", "limit-True", "limit-str", "offset-negative", "offset-float"],
)
async def test_audit_log_with_invalid_page_raises(
    bank: Bank, page: dict[str, object], error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=re.escape(message)):
        await bank.audit_log(**page)  # type: ignore[arg-type]  # runtime guard


# Closing accounts and clients (CR 14). close_account closes one empty account; close_client
# pays out and closes every account of a client, closes the client and disables its login, in
# one unit of work. Both are logged.


@pytest.fixture
async def empty_account(bank: Bank) -> Account:
    """Ann Smith's USD account, opened through ``bank`` with 0.00 USD: ready to be closed."""
    client = await add_client(bank, "Ann Smith", username="ann.smith")
    return await bank.open_account(client.id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID)


async def test_close_account_closes_an_empty_account(
    bank: Bank, empty_account: Account, admin: User
) -> None:
    closed = await bank.close_account(empty_account.id, performed_by=TEST_USER_ID)

    assert closed.id == empty_account.id
    assert closed.status is AccountStatus.CLOSED
    loaded = await bank.get_account(empty_account.id, actor=admin)
    assert loaded.status is AccountStatus.CLOSED
    assert loaded.balance == usd("0.00")


async def test_close_account_with_money_raises_and_changes_nothing(
    bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, admin: User
) -> None:
    with pytest.raises(
        AccountNotEmptyError,
        match=re.escape(
            f"Account {opened_account.id} still holds 100.00 USD; "
            "only an empty account can be closed"
        ),
    ):
        await bank.close_account(opened_account.id, performed_by=TEST_USER_ID)

    loaded = await bank.get_account(opened_account.id, actor=admin)
    assert loaded.status is AccountStatus.OPEN
    assert loaded.balance == usd("100.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(opened_account.id)
    assert len(ledger) == 1


async def test_close_account_twice_raises_account_closed(
    bank: Bank, empty_account: Account
) -> None:
    await bank.close_account(empty_account.id, performed_by=TEST_USER_ID)

    with pytest.raises(
        AccountClosedError, match=re.escape(f"Account {empty_account.id} is closed")
    ):
        await bank.close_account(empty_account.id, performed_by=TEST_USER_ID)


# Each call gets (bank, actor, closed account ID, open account ID) and touches the closed one.
@pytest.mark.parametrize(
    "call",
    [
        lambda bank, actor, closed, _: bank.deposit(closed, usd("10.00"), actor=actor),
        lambda bank, actor, closed, _: bank.withdraw(closed, usd("10.00"), actor=actor),
        lambda bank, actor, closed, other: bank.transfer(closed, other, usd("10.00"), actor=actor),
        lambda bank, actor, closed, other: bank.transfer(other, closed, usd("10.00"), actor=actor),
    ],
    ids=["deposit", "withdraw", "transfer-from", "transfer-to"],
)
async def test_closed_account_rejects_every_operation(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    empty_account: Account,
    opened_other_account: Account,
    admin: User,
    call: _AccountCall,
) -> None:
    await bank.close_account(empty_account.id, performed_by=TEST_USER_ID)

    with pytest.raises(
        AccountClosedError, match=re.escape(f"Account {empty_account.id} is closed")
    ):
        await call(bank, admin, empty_account.id, opened_other_account.id)

    assert (await bank.get_account(opened_other_account.id, actor=admin)).balance == usd("100.00")
    async with new_uow() as uow:
        ledger = await uow.transactions.list_by_account(empty_account.id)
    assert ledger == []


async def test_close_unknown_account_raises_account_not_found(bank: Bank) -> None:
    with pytest.raises(AccountNotFoundError, match=re.escape(f"Account {UNKNOWN_ID} not found")):
        await bank.close_account(UNKNOWN_ID, performed_by=TEST_USER_ID)


async def test_close_unknown_account_leaves_no_lock_behind(bank: Bank) -> None:
    with pytest.raises(AccountNotFoundError):
        await bank.close_account(UNKNOWN_ID, performed_by=TEST_USER_ID)

    # White-box, as in test_operation_on_unknown_account_leaves_no_lock_behind. `in` on a
    # defaultdict never inserts a key; only [] does.
    assert UNKNOWN_ID not in bank._locks


@pytest.mark.parametrize("name", ["account_id", "performed_by"])
async def test_close_account_with_string_id_raises_type_error(
    bank: Bank, empty_account: Account, name: str
) -> None:
    valid = {"account_id": empty_account.id, "performed_by": TEST_USER_ID}
    arguments = valid | {name: str(valid[name])}
    # Callable[..., ...] lets the test pass a str without a type: ignore.
    close_account: Callable[..., Awaitable[Account]] = bank.close_account

    with pytest.raises(TypeError, match=re.escape(f"{name} must be a UUID, not str")):
        await close_account(**arguments)


async def test_close_account_logs_account_closed_with_the_client(
    bank: Bank, new_uow: UnitOfWorkFactory, empty_account: Account
) -> None:
    await bank.close_account(empty_account.id, performed_by=TEST_USER_ID)

    closed, opened, created = await audit_entries(new_uow)
    assert closed.action is AuditAction.ACCOUNT_CLOSED
    assert closed.target_id == empty_account.id
    assert closed.performed_by == TEST_USER_ID
    assert closed.details == {"client_id": str(empty_account.client_id)}
    assert opened.action is AuditAction.ACCOUNT_OPENED
    assert created.action is AuditAction.CLIENT_CREATED


async def test_concurrent_close_and_deposit_never_both_succeed(
    bank: Bank, racing_bank: Bank, empty_account: Account, admin: User
) -> None:
    # racing_bank pauses before every commit. With the account's lock, the deposit waits for
    # the close to commit and then finds the account closed. Without it, the deposit reads the
    # open account while the close is paused, and its commit writes the account back OPEN.
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            racing_bank.close_account(empty_account.id, performed_by=TEST_USER_ID),
            racing_bank.deposit(empty_account.id, usd("10.00"), actor=admin),
            return_exceptions=True,
        )

    assert [type(result) for result in results] == [Account, AccountClosedError]
    loaded = await bank.get_account(empty_account.id, actor=admin)
    assert loaded.status is AccountStatus.CLOSED
    assert loaded.balance == usd("0.00")


def eur(amount: str) -> Money:
    """Build a EUR Money, like helpers.usd()."""
    return Money(Decimal(amount), Currency.EUR)


@pytest.fixture
async def ann_accounts(bank: Bank) -> tuple[Account, Account]:
    """Ann Smith (login ``ann.smith``) with a USD account at 100.00 and a EUR account at 50.00."""
    client = await add_client(bank, "Ann Smith", username="ann.smith")
    dollars = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    euros = await bank.open_account(
        client.id, Currency.EUR, eur("50.00"), performed_by=TEST_USER_ID
    )
    return dollars, euros


async def ledger_total(new_uow: UnitOfWorkFactory, account: Account) -> Money:
    """The sum of the account's committed ledger entries: it must equal the balance."""
    ledger = await ledger_of(new_uow, account.id)
    return sum((t.signed_amount for t in ledger), start=Money(Decimal("0"), account.currency))


async def test_close_client_marks_the_client_closed(
    bank: Bank, ann_accounts: tuple[Account, Account]
) -> None:
    dollars, _ = ann_accounts

    closed = await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    assert closed.id == dollars.client_id
    assert closed.status is ClientStatus.CLOSED
    assert (await bank.get_client(dollars.client_id)).status is ClientStatus.CLOSED


async def test_close_client_pays_out_every_balance(
    bank: Bank, new_uow: UnitOfWorkFactory, ann_accounts: tuple[Account, Account]
) -> None:
    dollars, euros = ann_accounts

    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    [_, dollar_payout] = await ledger_of(new_uow, dollars.id)
    [_, euro_payout] = await ledger_of(new_uow, euros.id)
    assert dollar_payout.type is TransactionType.CLOSING_PAYOUT
    assert dollar_payout.amount == usd("100.00")
    assert dollar_payout.balance_after == usd("0.00")
    assert dollar_payout.title == "Paid out externally"
    assert dollar_payout.performed_by == TEST_USER_ID
    assert dollar_payout.timestamp == FIXED_TIME
    assert euro_payout.type is TransactionType.CLOSING_PAYOUT
    assert euro_payout.amount == eur("50.00")
    assert euro_payout.balance_after == eur("0.00")


async def test_close_client_closes_every_account(
    bank: Bank, ann_accounts: tuple[Account, Account]
) -> None:
    dollars, _ = ann_accounts

    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    accounts = await bank.list_accounts(dollars.client_id)
    assert [(a.status, a.balance) for a in accounts] == [
        (AccountStatus.CLOSED, usd("0.00")),
        (AccountStatus.CLOSED, eur("0.00")),
    ]


async def test_close_client_disables_the_login(
    bank: Bank, ann_accounts: tuple[Account, Account]
) -> None:
    dollars, _ = ann_accounts

    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    login = await bank.get_user_by_username("ann.smith")  # kept, so the username stays taken
    assert login.is_active is False


async def test_close_client_keeps_the_ledger_invariant(
    bank: Bank, new_uow: UnitOfWorkFactory, ann_accounts: tuple[Account, Account], admin: User
) -> None:
    dollars, euros = ann_accounts

    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    assert await ledger_total(new_uow, dollars) == usd("0.00")
    assert await ledger_total(new_uow, euros) == eur("0.00")
    assert (await bank.get_account(dollars.id, actor=admin)).balance == usd("0.00")
    assert (await bank.get_account(euros.id, actor=admin)).balance == eur("0.00")


async def test_close_client_closes_empty_accounts_without_payout(
    bank: Bank, new_uow: UnitOfWorkFactory, empty_account: Account, admin: User
) -> None:
    await bank.close_client(empty_account.client_id, performed_by=TEST_USER_ID)

    assert (await bank.get_account(empty_account.id, actor=admin)).status is AccountStatus.CLOSED
    assert await ledger_of(new_uow, empty_account.id) == []  # no zero-amount entry


async def test_close_client_skips_accounts_closed_earlier(
    bank: Bank, new_uow: UnitOfWorkFactory, empty_account: Account, admin: User
) -> None:
    await bank.close_account(empty_account.id, performed_by=TEST_USER_ID)
    other = await bank.open_account(
        empty_account.client_id, Currency.USD, usd("10.00"), performed_by=TEST_USER_ID
    )

    await bank.close_client(empty_account.client_id, performed_by=TEST_USER_ID)

    assert (await bank.get_account(other.id, actor=admin)).status is AccountStatus.CLOSED
    entries = await audit_entries(new_uow)
    # One ACCOUNT_CLOSED from close_account, one from close_client (for `other` only).
    assert [e.target_id for e in entries if e.action is AuditAction.ACCOUNT_CLOSED] == [
        other.id,
        empty_account.id,
    ]


async def test_close_client_without_accounts_closes_the_client(bank: Bank) -> None:
    client = await add_client(bank, "Ann Smith")

    closed = await bank.close_client(client.id, performed_by=TEST_USER_ID)

    assert closed.status is ClientStatus.CLOSED


async def test_close_client_twice_raises_client_closed_and_logs_nothing_more(
    bank: Bank, ann_accounts: tuple[Account, Account]
) -> None:
    dollars, _ = ann_accounts
    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)
    before = await bank.audit_log()

    with pytest.raises(ClientClosedError, match=re.escape(f"Client {dollars.client_id} is closed")):
        await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    assert await bank.audit_log() == before


async def test_close_unknown_client_raises_client_not_found(bank: Bank) -> None:
    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {UNKNOWN_ID} not found")):
        await bank.close_client(UNKNOWN_ID, performed_by=TEST_USER_ID)


@pytest.mark.parametrize("name", ["client_id", "performed_by"])
async def test_close_client_with_string_id_raises_type_error(
    bank: Bank, ann_accounts: tuple[Account, Account], name: str
) -> None:
    valid = {"client_id": ann_accounts[0].client_id, "performed_by": TEST_USER_ID}
    arguments = valid | {name: str(valid[name])}
    close_client: Callable[..., Awaitable[Client]] = bank.close_client

    with pytest.raises(TypeError, match=re.escape(f"{name} must be a UUID, not str")):
        await close_client(**arguments)


# Each call gets (bank, client ID) and uses a client lock for that ID.
type _ClientLockingCall = Callable[[Bank, UUID], Awaitable[object]]


@pytest.mark.parametrize(
    "call",
    [
        lambda bank, client_id: bank.close_client(client_id, performed_by=TEST_USER_ID),
        lambda bank, client_id: bank.rename_client(
            client_id, "Ann Jones", performed_by=TEST_USER_ID
        ),
        lambda bank, client_id: bank.open_account(
            client_id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID
        ),
        lambda bank, client_id: bank.anonymise_client(client_id, performed_by=TEST_USER_ID),
    ],
    ids=["close-client", "rename-client", "open-account", "anonymise-client"],
)
async def test_client_locking_method_with_unknown_client_leaves_no_client_lock_behind(
    bank: Bank, call: _ClientLockingCall
) -> None:
    with pytest.raises(ClientNotFoundError):
        await call(bank, UNKNOWN_ID)

    # On the key, not on emptiness: other clients' locks may exist. `in` never inserts.
    assert UNKNOWN_ID not in bank._client_locks


@pytest.mark.parametrize(
    "fail_at",
    range(1, 10),
    ids=[
        "dollar-payout",
        "dollar-account",
        "euro-payout",
        "euro-account",
        "client",
        "login",
        "dollar-audit",
        "euro-audit",
        "client-audit",
    ],
)
async def test_close_client_stores_nothing_when_any_write_fails(
    bank: Bank,
    storage: InMemoryStorage,
    new_uow: UnitOfWorkFactory,
    ann_accounts: tuple[Account, Account],
    admin: User,
    fail_at: int,
) -> None:
    dollars, euros = ann_accounts
    audit_before = (await bank.audit_log()).total
    writes = WriteCounter(fail_at)
    crashing_bank = Bank(
        new_uow=lambda: CountingUnitOfWork(storage, writes=writes), clock=fixed_clock
    )

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    # Nine writes, one unit of work: whichever fails, nothing is stored. repr(storage) is not
    # enough here: it shows counts, and an update doesn't change a count.
    assert (await bank.get_client(dollars.client_id)).status is ClientStatus.ACTIVE
    loaded_dollars = await bank.get_account(dollars.id, actor=admin)
    loaded_euros = await bank.get_account(euros.id, actor=admin)
    assert (loaded_dollars.status, loaded_dollars.balance) == (AccountStatus.OPEN, usd("100.00"))
    assert (loaded_euros.status, loaded_euros.balance) == (AccountStatus.OPEN, eur("50.00"))
    assert (await bank.get_user_by_username("ann.smith")).is_active is True
    assert len(await ledger_of(new_uow, dollars.id)) == len(await ledger_of(new_uow, euros.id)) == 1
    assert (await bank.audit_log()).total == audit_before


async def test_close_client_without_a_login_raises_runtime_error_and_stores_nothing(
    bank: Bank, new_uow: UnitOfWorkFactory, admin: User
) -> None:
    # A broken invariant made by hand: create_client always stores a login with its client.
    client = Client("Ann Smith")
    account, opening = Account.open(
        client, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID, clock=fixed_clock
    )
    assert opening is not None  # narrows the type for mypy
    async with new_uow() as uow:
        await uow.clients.add(client)
        await uow.accounts.add(account)
        await uow.transactions.append(opening)

    with pytest.raises(RuntimeError, match=re.escape(f"Client {client.id} has no login")):
        await bank.close_client(client.id, performed_by=TEST_USER_ID)

    loaded = await bank.get_account(account.id, actor=admin)
    assert (loaded.status, loaded.balance) == (AccountStatus.OPEN, usd("100.00"))
    assert (await bank.get_client(client.id)).status is ClientStatus.ACTIVE
    # The failed close released every lock it took (AsyncExitStack unwinds on errors too):
    # the same Bank can still take the account's lock and the client's lock. A leaked lock
    # would make one of these wait forever, so the hang guard fails the test instead.
    async with asyncio.timeout(1):
        await bank.deposit(account.id, usd("10.00"), actor=admin)
        await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)


# Closed clients and accounts stay readable (AC3).


async def test_closed_client_and_accounts_remain_readable(
    bank: Bank, ann_accounts: tuple[Account, Account], admin: User
) -> None:
    dollars, euros = ann_accounts

    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    assert (await bank.get_client(dollars.client_id)).status is ClientStatus.CLOSED
    assert [c.status for c in await bank.list_clients()] == [ClientStatus.CLOSED]
    assert [a.id for a in await bank.list_accounts(dollars.client_id)] == [dollars.id, euros.id]
    assert (await bank.get_account(euros.id, actor=admin)).status is AccountStatus.CLOSED


async def test_statement_of_closed_account_shows_the_closing_payout(
    bank: Bank, ann_accounts: tuple[Account, Account], admin: User
) -> None:
    dollars, _ = ann_accounts
    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    statement = await bank.statement(dollars.id, actor=admin)

    assert [t.type for t in statement.transactions] == [
        TransactionType.DEPOSIT,
        TransactionType.CLOSING_PAYOUT,
    ]
    assert statement.total_out == usd("100.00")
    assert statement.closing_balance == usd("0.00")
    assert statement.account.status is AccountStatus.CLOSED


async def test_balances_report_includes_closed_clients_and_accounts(
    bank: Bank, ann_accounts: tuple[Account, Account]
) -> None:
    dollars, _ = ann_accounts
    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)

    report = await bank.balances_report()

    [entry] = report.clients
    assert entry.client.status is ClientStatus.CLOSED
    assert [a.status for a in entry.accounts] == [AccountStatus.CLOSED, AccountStatus.CLOSED]
    assert report.totals == {Currency.USD: usd("0.00"), Currency.EUR: eur("0.00")}


# The audit log of closing (AC5).


async def test_close_client_logs_one_account_closed_per_account_and_client_closed(
    bank: Bank, new_uow: UnitOfWorkFactory, ann_accounts: tuple[Account, Account]
) -> None:
    dollars, euros = ann_accounts
    client_id = dollars.client_id
    login = await bank.get_user_by_username("ann.smith")

    await bank.close_client(client_id, performed_by=TEST_USER_ID)

    # Equal times: the later-stored entry first. Exact details: IDs only, never an amount.
    client_closed, euros_closed, dollars_closed, *arrangement = await audit_entries(new_uow)
    assert client_closed.action is AuditAction.CLIENT_CLOSED
    assert client_closed.target_id == client_id
    assert client_closed.performed_by == TEST_USER_ID
    assert client_closed.details == {"user_id": str(login.id)}
    assert euros_closed.action is AuditAction.ACCOUNT_CLOSED
    assert euros_closed.target_id == euros.id
    assert euros_closed.details == {"client_id": str(client_id)}
    assert dollars_closed.action is AuditAction.ACCOUNT_CLOSED
    assert dollars_closed.target_id == dollars.id
    assert dollars_closed.details == {"client_id": str(client_id)}
    assert dollars_closed.performed_by == TEST_USER_ID
    assert len(arrangement) == 3  # CLIENT_CREATED and two ACCOUNT_OPENED


async def leave_as_is(bank: Bank, account: Account) -> None:
    """Arrange nothing more: the account stays open, with its 100.00."""


async def close_its_client(bank: Bank, account: Account) -> None:
    """Close the account's client first (which closes the account too)."""
    await bank.close_client(account.client_id, performed_by=TEST_USER_ID)


@pytest.mark.parametrize(
    ("arrange", "action", "error"),
    [
        (
            leave_as_is,
            lambda bank, account: bank.close_account(account.id, performed_by=TEST_USER_ID),
            AccountNotEmptyError,
        ),
        (
            close_its_client,
            lambda bank, account: bank.close_account(account.id, performed_by=TEST_USER_ID),
            AccountClosedError,
        ),
        (
            close_its_client,
            lambda bank, account: bank.close_client(account.client_id, performed_by=TEST_USER_ID),
            ClientClosedError,
        ),
    ],
    ids=["account-not-empty", "account-already-closed", "client-already-closed"],
)
async def test_rejected_close_logs_nothing(
    bank: Bank,
    opened_account: Account,
    arrange: Callable[[Bank, Account], Awaitable[None]],
    action: Callable[[Bank, Account], Awaitable[object]],
    error: type[Exception],
) -> None:
    await arrange(bank, opened_account)
    before = await bank.audit_log()

    with pytest.raises(error):
        await action(bank, opened_account)

    assert await bank.audit_log() == before


# Closing next to concurrent money operations. All use racing_bank (a yield before every
# commit) and asyncio.timeout(1) as a hang guard.


async def test_concurrent_close_client_and_deposit_keep_the_ledger_invariant(
    bank: Bank,
    racing_bank: Bank,
    new_uow: UnitOfWorkFactory,
    opened_account: Account,
    admin: User,
) -> None:
    # The deposit takes the account's lock first; the close waits for it and pays out 150.00.
    # Without the account locks the close pays out the 100.00 it read, the deposit's commit is
    # overwritten, and the ledger sums to 50.00 while the balance is 0.00.
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            racing_bank.close_client(opened_account.client_id, performed_by=TEST_USER_ID),
            racing_bank.deposit(opened_account.id, usd("50.00"), actor=admin),
            return_exceptions=True,
        )

    assert [type(result) for result in results] == [Client, Transaction]
    assert (await bank.get_account(opened_account.id, actor=admin)).balance == usd("0.00")
    assert await ledger_total(new_uow, opened_account) == usd("0.00")
    *_, payout = await ledger_of(new_uow, opened_account.id)
    assert payout.amount == usd("150.00")


async def test_concurrent_close_client_and_transfers_do_not_deadlock(
    bank: Bank, racing_bank: Bank, new_uow: UnitOfWorkFactory, admin: User
) -> None:
    client = await add_client(bank, "Ann Smith")
    first = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    second = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    pairs = ((first.id, second.id), (second.id, first.id))

    # Transfers queued after the close fail with AccountClosedError; only the end state counts.
    async with asyncio.timeout(1):
        await asyncio.gather(
            racing_bank.close_client(client.id, performed_by=TEST_USER_ID),
            *(
                racing_bank.transfer(source, target, usd("1.00"), actor=admin)
                for _ in range(50)
                for source, target in pairs
            ),
            return_exceptions=True,
        )

    for_first = await bank.get_account(first.id, actor=admin)
    for_second = await bank.get_account(second.id, actor=admin)
    assert (for_first.status, for_first.balance) == (AccountStatus.CLOSED, usd("0.00"))
    assert (for_second.status, for_second.balance) == (AccountStatus.CLOSED, usd("0.00"))
    assert await ledger_total(new_uow, first) == await ledger_total(new_uow, second) == usd("0.00")


async def test_keyed_retry_after_close_client_replays_the_original(
    bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account, admin: User
) -> None:
    original = await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
    await bank.close_client(opened_account.client_id, performed_by=TEST_USER_ID)

    # The retry asks "what happened to my request?": it did succeed, so it is replayed.
    replay = await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    assert replay.id == original.id
    assert len(await ledger_of(new_uow, opened_account.id)) == 3  # opening, deposit, payout
    with pytest.raises(AccountClosedError):
        await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key="key-2")


# A closed client is frozen (Q5), and client writes are serialised by the client's lock (Q6).


async def test_rename_closed_client_raises_client_closed(
    bank: Bank, opened_account: Account
) -> None:
    await bank.close_client(opened_account.client_id, performed_by=TEST_USER_ID)

    with pytest.raises(
        ClientClosedError, match=re.escape(f"Client {opened_account.client_id} is closed")
    ):
        await bank.rename_client(opened_account.client_id, "Ann Jones", performed_by=TEST_USER_ID)

    assert (await bank.get_client(opened_account.client_id)).name == "Ann Smith"


async def test_open_account_for_closed_client_raises_client_closed(
    bank: Bank, opened_account: Account
) -> None:
    await bank.close_client(opened_account.client_id, performed_by=TEST_USER_ID)

    with pytest.raises(
        ClientClosedError, match=re.escape(f"Client {opened_account.client_id} is closed")
    ):
        await bank.open_account(
            opened_account.client_id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID
        )

    assert [a.id for a in await bank.list_accounts(opened_account.client_id)] == [opened_account.id]


async def test_concurrent_close_client_and_rename_lose_no_update(
    bank: Bank, racing_bank: Bank, opened_account: Account
) -> None:
    client_id = opened_account.client_id

    # The rename waits for the client's lock and then finds the client closed. Without the
    # lock it renames the copy it read while the client was still active and "succeeds".
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            racing_bank.close_client(client_id, performed_by=TEST_USER_ID),
            racing_bank.rename_client(client_id, "Ann Jones", performed_by=TEST_USER_ID),
            return_exceptions=True,
        )

    assert [type(result) for result in results] == [Client, ClientClosedError]
    loaded = await bank.get_client(client_id)
    assert (loaded.status, loaded.name) == (ClientStatus.CLOSED, "Ann Smith")


async def test_concurrent_close_client_and_open_account_leave_no_open_account(
    bank: Bank, racing_bank: Bank, opened_account: Account
) -> None:
    client_id = opened_account.client_id

    # open_account waits for the client's lock and then finds the client closed. Without the
    # lock (or with the account IDs read before it), an OPEN account ends up under a CLOSED
    # client, missed by the close.
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            racing_bank.close_client(client_id, performed_by=TEST_USER_ID),
            racing_bank.open_account(
                client_id, Currency.USD, usd("10.00"), performed_by=TEST_USER_ID
            ),
            return_exceptions=True,
        )

    assert [type(result) for result in results] == [Client, ClientClosedError]
    accounts = await bank.list_accounts(client_id)
    assert [a.status for a in accounts] == [AccountStatus.CLOSED]


# Hard close (CR 15): anonymise_client erases a closed client's name and deletes its login; the
# ledger keeps every entry, with its name snapshots redacted.


@pytest.fixture
async def closed_account(bank: Bank, opened_account: Account) -> Account:
    """Ann Smith's USD account after closing Ann: CLOSED at 0.00, opening deposit and payout."""
    await close_client_of(bank, opened_account)
    return opened_account


@pytest.fixture
async def closed_ann(
    bank: Bank,
    ann_accounts: tuple[Account, Account],
    opened_other_account: Account,
    admin: User,
) -> tuple[Account, Account]:
    """Ann's USD and EUR accounts, closed after a 30.00 USD "Rent" transfer to Ben Jones.

    Both are CLOSED at 0.00, with payouts in the ledger.
    """
    dollars, euros = ann_accounts
    await bank.transfer(
        dollars.id, opened_other_account.id, usd("30.00"), actor=admin, title="Rent"
    )
    await bank.close_client(dollars.client_id, performed_by=TEST_USER_ID)
    return dollars, euros


async def test_anonymise_client_replaces_the_name_and_marks_it_anonymised(
    bank: Bank, closed_account: Account
) -> None:
    client_id = closed_account.client_id

    anonymised = await bank.anonymise_client(client_id, performed_by=TEST_USER_ID)

    expected = (client_id, "Anonymised client", ClientStatus.ANONYMISED)
    assert (anonymised.id, anonymised.name, anonymised.status) == expected
    loaded = await bank.get_client(client_id)
    assert (loaded.id, loaded.name, loaded.status) == expected
    assert [(c.name, c.status) for c in await bank.list_clients()] == [expected[1:]]
    [entry] = (await bank.balances_report()).clients
    assert (entry.client.name, entry.client.status) == expected[1:]


async def test_anonymise_client_deletes_the_login(bank: Bank, closed_account: Account) -> None:
    login = await bank.get_user_by_username("ann.smith")

    await bank.anonymise_client(closed_account.client_id, performed_by=TEST_USER_ID)

    # Deleted, not just disabled: neither the ID nor the username finds it.
    with pytest.raises(UserNotFoundError):
        await bank.get_user(login.id)
    with pytest.raises(UserNotFoundError):
        await bank.get_user_by_username("ann.smith")


async def test_anonymised_clients_username_can_be_registered_again(
    bank: Bank, closed_account: Account
) -> None:
    await bank.anonymise_client(closed_account.client_id, performed_by=TEST_USER_ID)

    successor = await add_client(bank, "Ann Smith", username="ann.smith")

    login = await bank.get_user_by_username("ann.smith")
    assert login.client_id == successor.id != closed_account.client_id


async def test_anonymise_active_client_raises_client_not_closed_and_changes_nothing(
    bank: Bank, new_uow: UnitOfWorkFactory, opened_account: Account
) -> None:
    client_id = opened_account.client_id

    with pytest.raises(
        ClientNotClosedError,
        match=re.escape(f"Client {client_id} is not closed; close it before anonymising"),
    ):
        await bank.anonymise_client(client_id, performed_by=TEST_USER_ID)

    loaded = await bank.get_client(client_id)
    assert (loaded.name, loaded.status) == ("Ann Smith", ClientStatus.ACTIVE)
    assert (await bank.get_user_by_username("ann.smith")).is_active is True
    assert [t.client_name for t in await ledger_of(new_uow, opened_account.id)] == ["Ann Smith"]


async def test_anonymise_unknown_client_raises_client_not_found(bank: Bank) -> None:
    with pytest.raises(ClientNotFoundError, match=re.escape(f"Client {UNKNOWN_ID} not found")):
        await bank.anonymise_client(UNKNOWN_ID, performed_by=TEST_USER_ID)


@pytest.mark.parametrize("name", ["client_id", "performed_by"])
async def test_anonymise_client_with_string_id_raises_type_error(
    bank: Bank, closed_account: Account, name: str
) -> None:
    valid = {"client_id": closed_account.client_id, "performed_by": TEST_USER_ID}
    arguments = valid | {name: str(valid[name])}
    anonymise_client: Callable[..., Awaitable[Client]] = bank.anonymise_client

    with pytest.raises(TypeError, match=re.escape(f"{name} must be a UUID, not str")):
        await anonymise_client(**arguments)


async def test_anonymise_client_twice_raises_client_anonymised_and_logs_nothing_more(
    bank: Bank, closed_account: Account
) -> None:
    client_id = closed_account.client_id
    await bank.anonymise_client(client_id, performed_by=TEST_USER_ID)
    before = await bank.audit_log()

    # Not the RuntimeError of a missing login: the status is checked before the login lookup.
    with pytest.raises(
        ClientAnonymisedError, match=re.escape(f"Client {client_id} is already anonymised")
    ):
        await bank.anonymise_client(client_id, performed_by=TEST_USER_ID)

    assert await bank.audit_log() == before


@pytest.mark.parametrize(
    "call",
    [
        lambda bank, client_id: bank.rename_client(
            client_id, "Ann Jones", performed_by=TEST_USER_ID
        ),
        lambda bank, client_id: bank.close_client(client_id, performed_by=TEST_USER_ID),
        lambda bank, client_id: bank.open_account(
            client_id, Currency.USD, usd("0.00"), performed_by=TEST_USER_ID
        ),
    ],
    ids=["rename-client", "close-client", "open-account"],
)
async def test_anonymised_client_cannot_be_renamed_closed_or_get_an_account(
    bank: Bank, closed_account: Account, call: _ClientLockingCall
) -> None:
    client_id = closed_account.client_id
    await bank.anonymise_client(client_id, performed_by=TEST_USER_ID)

    with pytest.raises(ClientClosedError, match=re.escape(f"Client {client_id} is closed")):
        await call(bank, client_id)

    assert (await bank.get_client(client_id)).name == "Anonymised client"


# The ledger is kept (AC3): every entry, under the same IDs, with only client_name redacted.


async def test_anonymise_client_keeps_every_ledger_entry(
    bank: Bank,
    new_uow: UnitOfWorkFactory,
    closed_ann: tuple[Account, Account],
    opened_other_account: Account,
) -> None:
    dollars, euros = closed_ann
    accounts = (dollars.id, euros.id, opened_other_account.id)
    before = [await ledger_of(new_uow, account_id) for account_id in accounts]

    await bank.anonymise_client(dollars.client_id, performed_by=TEST_USER_ID)

    dollars_before, euros_before, bens_before = before
    dollars_after, euros_after, bens_after = [
        await ledger_of(new_uow, account_id) for account_id in accounts
    ]
    # Same entries in the same order, each equal to its old self but for client_name (IDs,
    # amounts, balances, timestamps, performed_by, transfer_id and the "Rent" title included).
    assert dollars_after == [
        dataclasses.replace(t, client_name=ANONYMISED_CLIENT_NAME) for t in dollars_before
    ]
    assert euros_after == [
        dataclasses.replace(t, client_name=ANONYMISED_CLIENT_NAME) for t in euros_before
    ]
    # Ben's TRANSFER_IN holds Ben's name, not Ann's: untouched, title kept.
    assert bens_after == bens_before
    assert bens_after[-1].title == "Rent"
    assert [t.type for t in dollars_after] == [
        TransactionType.DEPOSIT,
        TransactionType.TRANSFER_OUT,
        TransactionType.CLOSING_PAYOUT,
    ]


async def test_anonymise_client_keeps_the_ledger_invariant(
    bank: Bank, new_uow: UnitOfWorkFactory, closed_ann: tuple[Account, Account], admin: User
) -> None:
    dollars, euros = closed_ann

    await bank.anonymise_client(dollars.client_id, performed_by=TEST_USER_ID)

    assert await ledger_total(new_uow, dollars) == usd("0.00")
    assert await ledger_total(new_uow, euros) == eur("0.00")
    assert (await bank.get_account(dollars.id, actor=admin)).balance == usd("0.00")
    assert (await bank.get_account(euros.id, actor=admin)).balance == eur("0.00")


async def test_statement_of_anonymised_clients_account_shows_the_placeholder(
    bank: Bank, closed_account: Account, admin: User
) -> None:
    await bank.anonymise_client(closed_account.client_id, performed_by=TEST_USER_ID)

    text = str(await bank.statement(closed_account.id, actor=admin))

    assert "(Anonymised client)" in text
    assert "Ann Smith" not in text


async def test_keyed_retry_after_anonymise_replays_the_redacted_entry(
    bank: Bank, opened_account: Account, admin: User
) -> None:
    original = await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
    await bank.close_client(opened_account.client_id, performed_by=TEST_USER_ID)
    await bank.anonymise_client(opened_account.client_id, performed_by=TEST_USER_ID)

    replay = await bank.deposit(opened_account.id, usd("10.00"), actor=admin, idempotency_key=KEY)

    # The same ledger entry, read back from the ledger: so it shows the placeholder now.
    assert replay == dataclasses.replace(original, client_name=ANONYMISED_CLIENT_NAME)


# Atomicity and concurrency of the hard close.


@pytest.mark.parametrize("fail_at", range(1, 5), ids=["login", "ledger", "client", "audit"])
async def test_anonymise_client_stores_nothing_when_any_write_fails(
    bank: Bank,
    storage: InMemoryStorage,
    new_uow: UnitOfWorkFactory,
    closed_account: Account,
    fail_at: int,
) -> None:
    client_id = closed_account.client_id
    audit_before = (await bank.audit_log()).total
    writes = WriteCounter(fail_at)
    crashing_bank = Bank(
        new_uow=lambda: CountingUnitOfWork(storage, writes=writes), clock=fixed_clock
    )

    with pytest.raises(SimulatedCrashError):
        await crashing_bank.anonymise_client(client_id, performed_by=TEST_USER_ID)

    # Four writes, one unit of work: whichever fails, nothing is stored.
    loaded = await bank.get_client(client_id)
    assert (loaded.name, loaded.status) == ("Ann Smith", ClientStatus.CLOSED)
    assert (await bank.get_user_by_username("ann.smith")).client_id == client_id
    ledger = await ledger_of(new_uow, closed_account.id)
    assert [t.client_name for t in ledger] == ["Ann Smith", "Ann Smith"]  # opening and payout
    assert (await bank.audit_log()).total == audit_before


async def test_anonymise_client_without_a_login_raises_runtime_error_and_stores_nothing(
    bank: Bank, new_uow: UnitOfWorkFactory
) -> None:
    # A broken invariant made by hand: create_client always stores a login with its client.
    client = Client("Ann Smith")
    client.close()
    async with new_uow() as uow:
        await uow.clients.add(client)

    with pytest.raises(RuntimeError, match=re.escape(f"Client {client.id} has no login")):
        await bank.anonymise_client(client.id, performed_by=TEST_USER_ID)

    loaded = await bank.get_client(client.id)
    assert (loaded.name, loaded.status) == ("Ann Smith", ClientStatus.CLOSED)
    assert (await bank.audit_log()).total == 0


async def test_concurrent_anonymise_twice_anonymises_once(
    bank: Bank, racing_bank: Bank, new_uow: UnitOfWorkFactory, closed_account: Account
) -> None:
    client_id = closed_account.client_id

    # The second call waits for the client's lock and then finds the client anonymised.
    # Without the lock both read CLOSED, both delete the still-committed login, and both log.
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            racing_bank.anonymise_client(client_id, performed_by=TEST_USER_ID),
            racing_bank.anonymise_client(client_id, performed_by=TEST_USER_ID),
            return_exceptions=True,
        )

    assert [type(result) for result in results] == [Client, ClientAnonymisedError]
    actions = Counter(entry.action for entry in await audit_entries(new_uow))
    assert actions[AuditAction.CLIENT_ANONYMISED] == 1


async def test_anonymise_client_racing_money_operations_on_its_closed_accounts(
    bank: Bank,
    racing_bank: Bank,
    new_uow: UnitOfWorkFactory,
    closed_account: Account,
    opened_other_account: Account,
    admin: User,
) -> None:
    # Lock invariant 2: no entry is ever appended for a closed account, so the client's ledger
    # entries are final once it is closed, and the client's lock alone is enough. A change
    # that let money reach a closed account would leave an entry with the old name here.
    async with asyncio.timeout(1):
        results = await asyncio.gather(
            racing_bank.anonymise_client(closed_account.client_id, performed_by=TEST_USER_ID),
            racing_bank.deposit(closed_account.id, usd("10.00"), actor=admin),
            racing_bank.transfer(
                opened_other_account.id, closed_account.id, usd("10.00"), actor=admin
            ),
            return_exceptions=True,
        )

    assert [type(result) for result in results] == [Client, AccountClosedError, AccountClosedError]
    ledger = await ledger_of(new_uow, closed_account.id)
    assert {t.client_name for t in ledger} == {"Anonymised client"}


# Privacy and audit (AC2, AC4).


@pytest.mark.parametrize("personal", ["Ann Smith", "Ann Jones", "ann.smith"])
async def test_anonymise_client_leaves_no_personal_data_in_storage(
    bank: Bank, storage: InMemoryStorage, opened_other_account: Account, personal: str
) -> None:
    # Every place a name could be copied to: an entry before and after a rename, a keyed
    # deposit (an idempotency record), a titled transfer, the payout, the audit log.
    client = await add_client(bank, "Ann Smith", username="ann.smith")
    account = await bank.open_account(
        client.id, Currency.USD, usd("100.00"), performed_by=TEST_USER_ID
    )
    await bank.rename_client(client.id, "Ann Jones", performed_by=TEST_USER_ID)
    customer = await bank.get_user_by_username("ann.smith")
    await bank.deposit(account.id, usd("10.00"), actor=customer, idempotency_key=KEY)
    await bank.transfer(
        account.id, opened_other_account.id, usd("5.00"), actor=customer, title="Rent"
    )
    await bank.close_client(client.id, performed_by=TEST_USER_ID)

    await bank.anonymise_client(client.id, performed_by=TEST_USER_ID)

    # White-box on purpose: the property "the name is nowhere", over every value of every
    # committed store, so a future field or store that copies the name fails this test.
    stores = (
        storage.clients,
        storage.accounts,
        storage.transactions,
        storage.users,
        storage.idempotency,
        storage.audit_log,
    )
    stored_text = " ".join(
        [
            *(repr(value) for store in stores for value in store.values()),
            *(str(entry) for entry in storage.audit_log.values()),
        ]
    )
    assert personal not in stored_text


async def test_anonymise_client_logs_client_anonymised_with_the_deleted_login(
    bank: Bank, new_uow: UnitOfWorkFactory, closed_account: Account
) -> None:
    login = await bank.get_user_by_username("ann.smith")

    await bank.anonymise_client(closed_account.client_id, performed_by=TEST_USER_ID)

    newest, *_ = await audit_entries(new_uow)
    assert newest.action is AuditAction.CLIENT_ANONYMISED
    assert newest.target_id == closed_account.client_id
    assert newest.performed_by == TEST_USER_ID
    assert newest.details == {"user_id": str(login.id)}  # the deleted login's ID, no username
