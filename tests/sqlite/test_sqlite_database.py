"""Tests for banking.sqlite.database: the URL rule, the engine's settings and the schema."""

import re
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from banking.sqlite.database import (
    SCHEMA_VERSION,
    create_schema,
    create_sqlite_engine,
    require_sqlite_url,
    session_maker,
)
from banking.sqlite.models import UserRow
from banking.user import Role
from helpers import TEST_PASSWORD_HASH, sqlite_url

TABLES = ["accounts", "audit_log", "clients", "idempotency_records", "transactions", "users"]


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """An engine on a new, empty SQLite file: no schema yet."""
    engine = create_sqlite_engine(sqlite_url(tmp_path / "bank.db"))
    yield engine
    await engine.dispose()  # close the pooled connections, so the file is released


async def pragma(engine: AsyncEngine, name: str) -> object:
    """The value of ``PRAGMA <name>`` on a connection of ``engine``."""
    async with engine.connect() as connection:
        result = await connection.exec_driver_sql(f"PRAGMA {name}")
        return result.scalar_one()


async def table_names(engine: AsyncEngine) -> list[str]:
    """The names of the tables in the database, sorted."""
    async with engine.connect() as connection:
        result = await connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        )
        return list(result.scalars())


def admin_row(username: str) -> UserRow:
    """A row of an active admin login with the test hash."""
    return UserRow(
        id=uuid4(),
        username=username,
        password_hash=TEST_PASSWORD_HASH,
        role=Role.ADMIN,
        client_id=None,
        is_active=True,
    )


# ---------- require_sqlite_url ----------


@pytest.mark.parametrize(
    "url",
    ["sqlite+aiosqlite:///bank.db", "sqlite+aiosqlite:///./data/bank.db"],
    ids=["relative", "dot-relative"],
)
def test_require_sqlite_url_accepts_aiosqlite_file(url: str) -> None:
    assert require_sqlite_url(url) == url


def test_require_sqlite_url_accepts_an_absolute_path(tmp_path: Path) -> None:
    url = sqlite_url(tmp_path / "bank.db")

    assert require_sqlite_url(url) == url


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("sqlite:///x.db", "must use the sqlite+aiosqlite driver"),
        ("postgresql+asyncpg://host/db", "must use the sqlite+aiosqlite driver"),
        ("not a url", "is not a valid database URL"),
        ("sqlite+aiosqlite://", "must name a database file"),
        ("sqlite+aiosqlite:///:memory:", "must name a database file"),
        ("sqlite+aiosqlite:///file:x?mode=memory&uri=true", "must name a database file"),
        ("sqlite+aiosqlite:///file::memory:?cache=shared&uri=true", "must name a database file"),
    ],
    ids=["sync-driver", "postgresql", "garbage", "no-database", "memory", "mode-memory", "shared"],
)
def test_require_sqlite_url_rejects(url: str, reason: str) -> None:
    with pytest.raises(ValueError, match=re.escape(reason)) as raised:
        require_sqlite_url(url)

    # A URL can carry a password (another driver's), so it never appears in the message.
    assert url not in str(raised.value)


def test_require_sqlite_url_rejects_a_non_string() -> None:
    with pytest.raises(TypeError, match=re.escape("database URL must be a str, not bytes")):
        require_sqlite_url(b"sqlite+aiosqlite:///bank.db")  # type: ignore[arg-type]  # runtime guard


# ---------- create_schema ----------


async def test_create_schema_creates_tables_and_stamps_version(engine: AsyncEngine) -> None:
    await create_schema(engine)

    assert await table_names(engine) == TABLES
    assert await pragma(engine, "user_version") == SCHEMA_VERSION


async def test_create_schema_twice_is_harmless(engine: AsyncEngine) -> None:
    await create_schema(engine)
    sessions = session_maker(engine)
    async with sessions() as session, session.begin():
        session.add(admin_row("kept.admin"))

    await create_schema(engine)

    async with sessions() as session:
        count = await session.scalar(select(func.count()).select_from(UserRow))
    assert count == 1  # the row from before the second call is still there
    assert await pragma(engine, "user_version") == SCHEMA_VERSION


async def test_create_schema_refuses_another_schema_version(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")

    with pytest.raises(
        RuntimeError,
        match=re.escape(f"schema version {SCHEMA_VERSION + 1}, but this app needs version 1"),
    ):
        await create_schema(engine)

    assert await table_names(engine) == []  # refused before creating anything


# ---------- the engine ----------


async def test_new_connections_use_wal(engine: AsyncEngine) -> None:
    assert await pragma(engine, "journal_mode") == "wal"


async def test_new_connections_wait_for_the_busy_timeout(tmp_path: Path) -> None:
    engine = create_sqlite_engine(sqlite_url(tmp_path / "bank.db"))

    timeout = await pragma(engine, "busy_timeout")
    await engine.dispose()

    assert timeout == 5000  # milliseconds: DEFAULT_BUSY_TIMEOUT


async def test_database_errors_do_not_show_parameters(engine: AsyncEngine) -> None:
    # Distinctive values, so they can't be confused with the SQL text or SQLite's own message
    # ("UNIQUE constraint failed: users.username").
    await create_schema(engine)
    sessions = session_maker(engine)
    async with sessions() as session, session.begin():
        session.add(admin_row("leak.probe"))

    async with sessions() as session:
        session.add(admin_row("leak.probe"))
        with pytest.raises(IntegrityError) as raised:
            await session.flush()

    message = str(raised.value)
    assert "leak.probe" not in message
    assert TEST_PASSWORD_HASH not in message
    assert "parameters: (" not in message
    assert "SQL parameters hidden" in message
