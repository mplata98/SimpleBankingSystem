"""Tests for banking.sqlite.unit_of_work and what only the SQLite repositories have.

The UnitOfWork and repository contracts are tested for every backend in tests/shared/; these
are the SQLite-specific promises: real persistence, the connection pool, the stored types.
"""

import re
import subprocess
import sys
from datetime import UTC
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import QueuePool

import banking.sqlite
from banking.account import Account
from banking.audit import AuditAction, AuditEntry
from banking.client import Client
from banking.exceptions import UserNotFoundError
from banking.idempotency import IDEMPOTENCY_KEY_TTL, IdempotencyRecord, request_fingerprint
from banking.sqlite import (
    SqliteAccountRepository,
    SqliteAuditLogRepository,
    SqliteClientRepository,
    SqliteIdempotencyRepository,
    SqliteTransactionRepository,
    SqliteUnitOfWork,
    SqliteUserRepository,
    create_schema,
    create_sqlite_engine,
    require_sqlite_url,
    session_maker,
)
from banking.sqlite.models import UserRow
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import Role, User
from helpers import FIXED_TIME, TEST_PASSWORD_HASH, TEST_USER_ID, fixed_clock, sqlite_url, usd


class SimulatedCrashError(Exception):
    """Stands in for any failure inside a unit of work."""


async def test_data_survives_a_new_engine_on_the_same_file(tmp_path: Path, client: Client) -> None:
    url = sqlite_url(tmp_path / "bank.db")
    first_engine = create_sqlite_engine(url)
    await create_schema(first_engine)
    async with SqliteUnitOfWork(session_maker(first_engine)) as uow:
        await uow.clients.add(client)
    await first_engine.dispose()  # what a shutdown does: every connection closed

    restarted = create_sqlite_engine(url)
    await create_schema(restarted)  # what the next startup does: harmless on an existing file
    async with SqliteUnitOfWork(session_maker(restarted)) as uow:
        loaded = await uow.clients.get(client.id)
    await restarted.dispose()

    assert (loaded.id, loaded.name) == (client.id, "Ann Smith")


async def test_unit_of_work_returns_its_connection_to_the_pool(
    sqlite_engine: AsyncEngine, sqlite_new_uow: UnitOfWorkFactory, client: Client
) -> None:
    async with sqlite_new_uow() as uow:
        await uow.clients.add(client)
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)  # a file database gets an AsyncAdaptedQueuePool
    after_success = pool.checkedout()

    async def read_then_crash() -> None:
        async with sqlite_new_uow() as uow:
            await uow.clients.list_all()
            raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        await read_then_crash()

    assert after_success == 0
    assert pool.checkedout() == 0


async def test_unit_of_work_returns_its_connection_when_the_commit_fails(
    sqlite_engine: AsyncEngine, sqlite_new_uow: UnitOfWorkFactory, client: Client
) -> None:
    # A trigger makes the INSERT (which runs at commit, in the flush) fail, the way a lock
    # timeout or a unique index can fail a real commit.
    async with sqlite_engine.begin() as connection:
        await connection.exec_driver_sql(
            "CREATE TRIGGER refuse_clients BEFORE INSERT ON clients "
            "BEGIN SELECT RAISE(ABORT, 'refused by the test'); END"
        )

    kept: list[object] = []  # holds a repository, so the session outlives the block

    async def commit_that_fails() -> None:
        async with sqlite_new_uow() as uow:
            kept.append(uow.clients)  # as a leaked reference would
            await uow.clients.add(client)  # only staged: the INSERT runs in the commit

    with pytest.raises(IntegrityError, match="refused by the test"):
        await commit_that_fails()

    # A failed commit leaves the session holding its connection: only close() returns it.
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.checkedout() == 0


async def test_sqlite_unit_of_work_repr_shows_whether_active(
    sqlite_new_uow: UnitOfWorkFactory,
) -> None:
    uow = sqlite_new_uow()

    before = repr(uow)
    async with uow:
        inside = repr(uow)

    # Never the URL or the file path.
    assert before == "SqliteUnitOfWork(active=False)"
    assert inside == "SqliteUnitOfWork(active=True)"


async def test_exit_without_enter_raises_runtime_error(sqlite_new_uow: UnitOfWorkFactory) -> None:
    uow = sqlite_new_uow()

    # Only a caller that bypasses `async with` can do this: a bug, reported loudly.
    with pytest.raises(RuntimeError, match=re.escape("SqliteUnitOfWork is not active")):
        await uow.__aexit__(None, None, None)


async def test_repository_reprs_show_no_data(sqlite_new_uow: UnitOfWorkFactory, user: User) -> None:
    async with sqlite_new_uow() as uow:
        await uow.users.add(user)
        await uow.users.delete(user.id)
        reprs = [
            repr(uow.clients),
            repr(uow.accounts),
            repr(uow.transactions),
            repr(uow.users),
            repr(uow.idempotency),
            repr(uow.audit_log),
        ]

    assert reprs == [
        "SqliteClientRepository()",
        "SqliteAccountRepository()",
        "SqliteTransactionRepository()",
        "SqliteUserRepository(deleted=1)",
        "SqliteIdempotencyRepository()",
        "SqliteAuditLogRepository()",
    ]


async def test_delete_flushes_so_the_username_is_free_at_once(
    sqlite_engine: AsyncEngine, sqlite_new_uow: UnitOfWorkFactory, user: User
) -> None:
    async with sqlite_new_uow() as uow:
        await uow.users.add(user)
    successor = UserRow(
        id=uuid4(),
        username=user.username,
        password_hash=TEST_PASSWORD_HASH,
        role=Role.ADMIN,
        client_id=None,
        is_active=True,
    )

    async with session_maker(sqlite_engine)() as session, session.begin():
        await SqliteUserRepository(session).delete(user.id)
        # No query in between that could autoflush: only delete()'s own flush removed the row
        # before this INSERT, which would otherwise come first (inserts before deletes).
        session.add(successor)
        await session.flush()

    async with sqlite_new_uow() as uow:
        loaded = await uow.users.get_by_username(user.username)
    assert loaded.id == successor.id


async def test_money_columns_are_stored_as_text(
    sqlite_engine: AsyncEngine, sqlite_new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    deposit = account.deposit(
        usd("10.50"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
    )
    async with sqlite_new_uow() as uow:
        await uow.accounts.add(account)
        await uow.transactions.append(deposit)

    async with sqlite_engine.connect() as connection:
        balance = await connection.exec_driver_sql("SELECT typeof(balance), balance FROM accounts")
        entry = await connection.exec_driver_sql(
            "SELECT typeof(amount), typeof(balance_after) FROM transactions"
        )
        stored_balance = balance.one()
        stored_entry = entry.one()

    # 'text', never 'real': SQLite never sees a float, so no digit is ever rounded away.
    assert tuple(stored_balance) == ("text", "110.50")
    assert tuple(stored_entry) == ("text", "text")


async def test_timestamps_come_back_with_datetime_utc(
    sqlite_new_uow: UnitOfWorkFactory, account: Account, client: Client
) -> None:
    deposit = account.deposit(
        usd("1.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
    )
    entry = AuditEntry(
        timestamp=FIXED_TIME,
        performed_by=TEST_USER_ID,
        action=AuditAction.CLIENT_CREATED,
        target_id=client.id,
    )
    record = IdempotencyRecord(
        user_id=TEST_USER_ID,
        key="key-1",
        fingerprint=request_fingerprint("DEPOSIT", str(account.id), "1.00", "USD"),
        transaction_id=deposit.id,
        expires_at=FIXED_TIME + IDEMPOTENCY_KEY_TTL,
    )
    async with sqlite_new_uow() as uow:
        await uow.transactions.append(deposit)
        await uow.audit_log.append(entry)
        await uow.idempotency.save(record)

    async with sqlite_new_uow() as uow:
        loaded_deposit = await uow.transactions.get(deposit.id)
        loaded_entries = await uow.audit_log.list_newest_first(limit=1, offset=0)
        loaded_record = await uow.idempotency.get(TEST_USER_ID, "key-1")

    assert loaded_record is not None
    # `is UTC`: the singleton the domain checks, not just "an offset of zero".
    assert loaded_deposit.timestamp.tzinfo is UTC
    assert loaded_entries[0].timestamp.tzinfo is UTC
    assert loaded_record.expires_at.tzinfo is UTC


async def test_a_stale_update_of_a_deleted_user_does_not_bring_it_back(
    sqlite_new_uow: UnitOfWorkFactory, user: User
) -> None:
    # In memory, update() is an upsert and Bank's per-client lock prevents this; here the
    # deleted row is simply gone (lock invariant 1 has a database-level backstop).
    async with sqlite_new_uow() as uow:
        await uow.users.add(user)
    async with sqlite_new_uow() as uow:
        stale = await uow.users.get(user.id)
    async with sqlite_new_uow() as uow:
        await uow.users.delete(user.id)
    stale.deactivate()

    async def update_the_stale_copy() -> None:
        async with sqlite_new_uow() as uow:
            await uow.users.update(stale)

    with pytest.raises(UserNotFoundError, match=re.escape(f"User {user.id} not found")):
        await update_the_stale_copy()


def test_sqlite_names_are_importable_from_subpackage() -> None:
    # As in test_package.py: the import at the top proves the names are importable; __all__
    # declares exactly which names form the subpackage's public API.
    assert set(banking.sqlite.__all__) == {
        "DEFAULT_BUSY_TIMEOUT",
        "SCHEMA_VERSION",
        SqliteAccountRepository.__name__,
        SqliteAuditLogRepository.__name__,
        SqliteClientRepository.__name__,
        SqliteIdempotencyRepository.__name__,
        SqliteTransactionRepository.__name__,
        SqliteUnitOfWork.__name__,
        SqliteUserRepository.__name__,
        create_schema.__name__,
        create_sqlite_engine.__name__,
        require_sqlite_url.__name__,
        session_maker.__name__,
    }


def test_importing_banking_does_not_import_sqlalchemy() -> None:
    # The domain stays free of the database: only the composition root imports banking.sqlite.
    # A fresh interpreter, because this test run has imported SQLAlchemy long ago.
    check = "import banking, sys; print('sqlalchemy' in sys.modules)"
    result = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "False"
