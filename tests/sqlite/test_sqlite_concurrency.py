"""Concurrency safety at the database level: BEGIN IMMEDIATE and the optimistic versions.

These tests use the repositories directly, with no Bank and so no asyncio lock: whatever keeps
the data right here is the database. aiosqlite runs SQLite on a thread of its own, so a unit
of work that waits for the write lock really suspends, and other tasks run meanwhile.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm.exc import StaleDataError

from banking.account import Account
from banking.client import Client
from banking.money import Currency
from banking.sqlite import (
    SqliteAccountRepository,
    SqliteClientRepository,
    SqliteUnitOfWork,
    SqliteUserRepository,
    create_schema,
    create_sqlite_engine,
    session_maker,
)
from banking.sqlite.models import AccountRow, ClientRow, UserRow
from banking.unit_of_work import UnitOfWorkFactory
from banking.user import Role, User
from helpers import TEST_PASSWORD_HASH, TEST_USER_ID, fixed_clock, sqlite_url, usd

SHORT_BUSY_TIMEOUT = timedelta(seconds=0.1)
"""Long enough for a real lock wait, short enough that a test expecting a timeout is quick."""


@pytest.fixture
async def impatient_engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """An engine that gives up waiting for the write lock after SHORT_BUSY_TIMEOUT."""
    engine = create_sqlite_engine(sqlite_url(tmp_path / "bank.db"), busy_timeout=SHORT_BUSY_TIMEOUT)
    await create_schema(engine)
    yield engine
    await engine.dispose()


@pytest.fixture
def impatient_new_uow(impatient_engine: AsyncEngine) -> UnitOfWorkFactory:
    """Creates units of work over ``impatient_engine``."""
    sessions = session_maker(impatient_engine)
    return lambda: SqliteUnitOfWork(sessions)


@pytest.fixture
async def stored_account(sqlite_new_uow: UnitOfWorkFactory, client: Client) -> Account:
    """An empty USD account of ``client``, both stored."""
    account = Account(client.id, Currency.USD)
    async with sqlite_new_uow() as uow:
        await uow.clients.add(client)
        await uow.accounts.add(account)
    return account


async def test_concurrent_read_modify_write_without_bank_locks_loses_no_update(
    sqlite_new_uow: UnitOfWorkFactory, stored_account: Account, client: Client
) -> None:
    async def deposit_30() -> None:
        async with sqlite_new_uow() as uow:
            loaded = await uow.accounts.get(stored_account.id)
            await asyncio.sleep(0)  # a yield point between read and write: the race window
            loaded.deposit(
                usd("30.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock
            )
            await uow.accounts.update(loaded)

    # The second unit of work's BEGIN IMMEDIATE waits until the first one commits, so it reads
    # 30.00, not 0.00. Without it, both would read 0.00 and one deposit would be lost.
    async with asyncio.timeout(5):  # a hang guard, not a wait
        await asyncio.gather(deposit_30(), deposit_30())

    async with sqlite_new_uow() as uow:
        after = await uow.accounts.get(stored_account.id)
    assert after.balance == usd("60.00")


async def read_clients(new_uow: UnitOfWorkFactory) -> None:
    """A unit of work that only reads."""
    async with new_uow() as uow:
        await uow.clients.list_all()


async def test_a_reading_unit_of_work_already_holds_the_write_lock(
    impatient_new_uow: UnitOfWorkFactory,
) -> None:
    async with impatient_new_uow() as uow:
        await uow.clients.list_all()  # only a read, and the transaction holds the lock already
        other = asyncio.create_task(read_clients(impatient_new_uow))
        # Waits SHORT_BUSY_TIMEOUT for the lock in its own task, then gives up.
        with pytest.raises(OperationalError, match="database is locked"):
            await other


async def test_nested_unit_of_work_in_one_task_fails_with_database_locked(
    impatient_new_uow: UnitOfWorkFactory,
) -> None:
    # Lock invariant 3: never open a second unit of work inside one. The inner one waits for a
    # lock its own outer one holds, so it can only time out. (Not a hang: the busy timeout.)
    async with impatient_new_uow() as uow:
        await uow.clients.list_all()
        with pytest.raises(OperationalError, match="database is locked"):
            await read_clients(impatient_new_uow)


async def test_update_increments_version(
    sqlite_engine: AsyncEngine,
    sqlite_new_uow: UnitOfWorkFactory,
    stored_account: Account,
    client: Client,
) -> None:
    async with sqlite_new_uow() as uow:
        loaded = await uow.accounts.get(stored_account.id)
        # A real change of value: equal values write nothing, so the version would not move.
        loaded.deposit(usd("1.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)
        await uow.accounts.update(loaded)

    async with session_maker(sqlite_engine)() as session:
        version = await session.scalar(
            select(AccountRow.version).where(AccountRow.id == stored_account.id)
        )
    assert version == 2  # 1 on insert, 2 after the update


async def test_update_after_a_concurrent_change_raises_stale_data_error(
    sqlite_engine: AsyncEngine, stored_account: Account, client: Client
) -> None:
    async def update_after_another_writer() -> None:
        async with session_maker(sqlite_engine)() as session, session.begin():
            accounts = SqliteAccountRepository(session)
            loaded = await accounts.get(stored_account.id)  # the row now holds version 1
            # What another writer would do. synchronize_session=False leaves the loaded row
            # (and the version it remembers) alone, as another process would.
            await session.execute(
                update(AccountRow)
                .where(AccountRow.id == stored_account.id)
                .values(version=AccountRow.version + 1)
                .execution_options(synchronize_session=False)
            )
            loaded.deposit(usd("5.00"), client=client, performed_by=TEST_USER_ID, clock=fixed_clock)
            await accounts.update(loaded)  # only stages: no SQL yet
            await session.flush()  # UPDATE ... WHERE version = 1 matches no row

    with pytest.raises(StaleDataError):
        await update_after_another_writer()


async def test_client_update_after_a_concurrent_change_raises_stale_data_error(
    sqlite_engine: AsyncEngine, stored_account: Account, client: Client
) -> None:
    # The same check for the clients table: its repository must keep the row it read, too.
    async def rename_after_another_writer() -> None:
        async with session_maker(sqlite_engine)() as session, session.begin():
            clients = SqliteClientRepository(session)
            loaded = await clients.get(client.id)  # the row now holds version 1
            await session.execute(
                update(ClientRow)
                .where(ClientRow.id == client.id)
                .values(version=ClientRow.version + 1)
                .execution_options(synchronize_session=False)
            )
            loaded.rename("Ann Jones")
            await clients.update(loaded)
            await session.flush()  # UPDATE ... WHERE version = 1 matches no row

    with pytest.raises(StaleDataError):
        await rename_after_another_writer()


async def test_user_update_after_a_concurrent_change_raises_stale_data_error(
    sqlite_engine: AsyncEngine, sqlite_new_uow: UnitOfWorkFactory, client: Client
) -> None:
    # And for the users table. update() only, no delete(): delete's own bookkeeping must not
    # be what notices a repository that forgot the row it read.
    user = User(
        username="ann.smith",
        password_hash=TEST_PASSWORD_HASH,
        role=Role.CUSTOMER,
        client_id=client.id,
    )
    async with sqlite_new_uow() as uow:
        await uow.users.add(user)

    async def deactivate_after_another_writer() -> None:
        async with session_maker(sqlite_engine)() as session, session.begin():
            users = SqliteUserRepository(session)
            loaded = await users.get(user.id)  # the row now holds version 1
            await session.execute(
                update(UserRow)
                .where(UserRow.id == user.id)
                .values(version=UserRow.version + 1)
                .execution_options(synchronize_session=False)
            )
            loaded.deactivate()
            await users.update(loaded)
            await session.flush()  # UPDATE ... WHERE version = 1 matches no row

    with pytest.raises(StaleDataError):
        await deactivate_after_another_writer()
