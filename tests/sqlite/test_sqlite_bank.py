"""Bank end to end on SQLite: the same Bank class, unchanged, over the SQLite unit of work.

The Bank tests in tests/test_bank.py run in memory. These run every kind of write path once
more on a real database file, plus the races, which here suspend for real (aiosqlite) instead
of through YieldingUnitOfWork.
"""

import asyncio
from collections import Counter
from datetime import timedelta
from pathlib import Path

import pytest

from banking.account import Account, AccountStatus
from banking.audit import AuditAction
from banking.bank import Bank
from banking.client import ANONYMISED_CLIENT_NAME, ClientStatus
from banking.exceptions import (
    IdempotencyKeyInUseError,
    InsufficientFundsError,
)
from banking.money import Currency
from banking.sqlite import SqliteUnitOfWork, create_schema, create_sqlite_engine, session_maker
from banking.transaction import Transaction, TransactionType
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import User
from helpers import FIXED_TIME, TEST_PASSWORD_HASH, add_client, fixed_clock, sqlite_url, usd

KEY = "retry-key-1"


@pytest.fixture
async def admin(sqlite_bank: Bank) -> User:
    """The admin login ``admin``, stored on SQLite (overrides the in-memory one)."""
    return await sqlite_bank.create_admin("admin", TEST_PASSWORD_HASH)


async def open_account_with(bank: Bank, admin: User, name: str, amount: str) -> Account:
    """A new client called ``name`` with a USD account holding ``amount``."""
    client = await add_client(bank, name)
    return await bank.open_account(client.id, Currency.USD, usd(amount), performed_by=admin.id)


async def ledger_of(new_uow: UnitOfWorkFactory, account: Account) -> list[Transaction]:
    """The account's committed ledger entries, oldest first."""
    async with new_uow() as uow:
        return await uow.transactions.list_by_account(account.id)


async def test_client_lifecycle_on_sqlite(sqlite_bank: Bank, admin: User) -> None:
    bank = sqlite_bank
    ann = await add_client(bank, "Ann Smith", username="ann.smith")
    await bank.rename_client(ann.id, "Ann Jones", performed_by=admin.id)
    account = await bank.open_account(ann.id, Currency.USD, usd("100.00"), performed_by=admin.id)
    other = await open_account_with(bank, admin, "Ben Brown", "0.00")
    await bank.deposit(account.id, usd("50.00"), actor=admin)
    await bank.withdraw(account.id, usd("20.00"), actor=admin)
    await bank.transfer(account.id, other.id, usd("30.00"), actor=admin, title="Rent")

    statement = await bank.statement(
        account.id, actor=admin, start=FIXED_TIME, end=FIXED_TIME + timedelta(days=1)
    )
    report = await bank.balances_report()
    closed = await bank.close_client(ann.id, performed_by=admin.id)
    anonymised = await bank.anonymise_client(ann.id, performed_by=admin.id)
    successor = await add_client(bank, "Cara Lee", username="ann.smith")  # the name is free
    audit = await bank.audit_log()

    assert [t.type for t in statement.transactions] == [
        TransactionType.DEPOSIT,
        TransactionType.DEPOSIT,
        TransactionType.WITHDRAWAL,
        TransactionType.TRANSFER_OUT,
    ]
    assert statement.closing_balance == usd("100.00")
    assert report.totals == {Currency.USD: usd("130.00")}
    assert closed.status is ClientStatus.CLOSED
    assert (anonymised.name, anonymised.status) == (ANONYMISED_CLIENT_NAME, ClientStatus.ANONYMISED)
    after = await bank.get_account(account.id, actor=admin)
    assert (after.balance, after.status) == (usd("0.00"), AccountStatus.CLOSED)
    assert successor.name == "Cara Lee"
    assert audit.entries[0].target_id == successor.id  # newest first: equal times, seq decides
    assert Counter(entry.action for entry in audit.entries) == {
        AuditAction.CLIENT_CREATED: 3,
        AuditAction.CLIENT_RENAMED: 1,
        AuditAction.ACCOUNT_OPENED: 2,
        AuditAction.ACCOUNT_CLOSED: 1,
        AuditAction.CLIENT_CLOSED: 1,
        AuditAction.CLIENT_ANONYMISED: 1,
    }


async def test_hard_close_on_sqlite_erases_the_name_from_the_ledger(
    sqlite_bank: Bank, sqlite_new_uow: UnitOfWorkFactory, admin: User
) -> None:
    account = await open_account_with(sqlite_bank, admin, "Ann Smith", "10.00")
    await sqlite_bank.close_client(account.client_id, performed_by=admin.id)

    await sqlite_bank.anonymise_client(account.client_id, performed_by=admin.id)

    ledger = await ledger_of(sqlite_new_uow, account)
    assert {t.client_name for t in ledger} == {ANONYMISED_CLIENT_NAME}
    assert [t.type for t in ledger] == [TransactionType.DEPOSIT, TransactionType.CLOSING_PAYOUT]
    async with sqlite_new_uow() as uow:
        login = await uow.users.get_by_client(account.client_id)
    assert login is None


async def test_keyed_deposit_replays_after_restart(tmp_path: Path) -> None:
    url = sqlite_url(tmp_path / "bank.db")
    engine = create_sqlite_engine(url)
    await create_schema(engine)
    sessions = session_maker(engine)
    bank = Bank(new_uow=lambda: SqliteUnitOfWork(sessions), clock=fixed_clock)
    admin = await bank.create_admin("admin", TEST_PASSWORD_HASH)
    account = await open_account_with(bank, admin, "Ann Smith", "100.00")
    original = await bank.deposit(account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
    await engine.dispose()

    restarted = create_sqlite_engine(url)
    await create_schema(restarted)
    restarted_sessions = session_maker(restarted)
    new_bank = Bank(new_uow=lambda: SqliteUnitOfWork(restarted_sessions), clock=fixed_clock)
    replay = await new_bank.deposit(account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
    balance = (await new_bank.get_account(account.id, actor=admin)).balance
    await restarted.dispose()

    assert replay == original  # the stored entry, not a new deposit
    assert balance == usd("110.00")


# Races. asyncio.timeout(5) is a hang guard, not a wait: a lock that is never released fails
# the test instead of freezing the suite.


async def test_concurrent_withdrawals_never_overdraw(
    sqlite_bank: Bank, sqlite_new_uow: UnitOfWorkFactory, admin: User
) -> None:
    account = await open_account_with(sqlite_bank, admin, "Ann Smith", "100.00")

    async with asyncio.timeout(5):
        results = await asyncio.gather(
            *(sqlite_bank.withdraw(account.id, usd("30.00"), actor=admin) for _ in range(10)),
            return_exceptions=True,
        )

    assert Counter(type(result) for result in results) == {
        Transaction: 3,
        InsufficientFundsError: 7,
    }
    after = await sqlite_bank.get_account(account.id, actor=admin)
    ledger = await ledger_of(sqlite_new_uow, account)
    assert after.balance == usd("10.00")
    assert sum((t.signed_amount for t in ledger), start=usd("0.00")) == after.balance


async def test_opposite_concurrent_transfers_finish_and_keep_the_total(
    sqlite_bank: Bank, admin: User
) -> None:
    first = await open_account_with(sqlite_bank, admin, "Ann Smith", "100.00")
    second = await open_account_with(sqlite_bank, admin, "Ben Brown", "100.00")
    pairs = ((first.id, second.id), (second.id, first.id))

    async with asyncio.timeout(5):  # a deadlock fails the test instead of freezing the suite
        await asyncio.gather(
            *(
                sqlite_bank.transfer(source, target, usd("1.00"), actor=admin)
                for _ in range(10)
                for source, target in pairs
            )
        )

    report = await sqlite_bank.balances_report()
    assert report.totals == {Currency.USD: usd("200.00")}
    assert (await sqlite_bank.get_account(first.id, actor=admin)).balance == usd("100.00")


async def test_concurrent_keyed_retries_move_money_once(
    sqlite_bank: Bank, sqlite_new_uow: UnitOfWorkFactory, admin: User
) -> None:
    account = await open_account_with(sqlite_bank, admin, "Ann Smith", "100.00")

    async with asyncio.timeout(5):
        results = await asyncio.gather(
            *(
                sqlite_bank.deposit(account.id, usd("10.00"), actor=admin, idempotency_key=KEY)
                for _ in range(10)
            ),
            return_exceptions=True,
        )

    # Only the guarantee: the interleaving on a real database is not the test's to choose, so
    # a retry either replays the stored entry or finds the key still in flight.
    created = {result.id for result in results if isinstance(result, Transaction)}
    assert len(created) == 1
    assert all(isinstance(r, Transaction | IdempotencyKeyInUseError) for r in results)
    assert (await sqlite_bank.get_account(account.id, actor=admin)).balance == usd("110.00")
    assert len(await ledger_of(sqlite_new_uow, account)) == 2
