"""The SQLite engine, its transaction settings, the schema and the session factory.

Module functions, not a ``Database`` class: the composition root (the API's lifespan, or a
test fixture) calls them once and passes the results on.
"""

from datetime import timedelta
from typing import Final

from sqlalchemy import Connection, event
from sqlalchemy.engine import make_url
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import ConnectionPoolEntry

from banking.sqlite.models import Base

SCHEMA_VERSION: Final = 1
"""The schema this code creates and expects, stamped as ``PRAGMA user_version``."""

DEFAULT_BUSY_TIMEOUT: Final = timedelta(seconds=5)
"""How long a unit of work waits for the database's write lock before it fails."""

_DRIVER: Final = "sqlite+aiosqlite"


def require_sqlite_url(url: str) -> str:
    """Return url if it is a ``sqlite+aiosqlite`` URL of a database file, else raise.

    In-memory databases (``:memory:``, ``mode=memory``) are refused: SQLAlchemy gives them one
    shared connection, so two concurrent units of work would share one transaction. The URL is
    never part of a message: another driver's URL could carry a password.

    Raises:
        TypeError: If url is not a str.
        ValueError: If url is not a valid URL, uses another driver, or names no database file.
    """
    if not isinstance(url, str):
        raise TypeError(f"The database URL must be a str, not {type(url).__name__}")
    try:
        parsed = make_url(url)
    except ArgumentError:
        raise ValueError("The database URL is not a valid database URL") from None
    if parsed.drivername != _DRIVER:
        raise ValueError(f"The database URL must use the {_DRIVER} driver")
    database = parsed.database or ""
    if not database or ":memory:" in database or parsed.query.get("mode") == "memory":
        raise ValueError("The database URL must name a database file, not an in-memory database")
    return url


def create_sqlite_engine(
    url: str, *, busy_timeout: timedelta = DEFAULT_BUSY_TIMEOUT
) -> AsyncEngine:
    """Create the engine: every transaction is ``BEGIN IMMEDIATE``, every connection uses WAL.

    ``busy_timeout`` is how long a transaction waits for another one's write lock before it
    fails with ``OperationalError: database is locked``. Tests shorten it.

    Raises:
        TypeError, ValueError: As require_sqlite_url.
    """
    engine = create_async_engine(
        require_sqlite_url(url),
        connect_args={"timeout": busy_timeout.total_seconds()},
        # Error messages and logs show the SQL but never the values: those hold names,
        # usernames and password hashes. (Like switching off Hibernate's bind logging.)
        hide_parameters=True,
    )
    # The listeners go on the sync engine underneath: SQLAlchemy's async layer runs the same
    # core, and its events are the sync ones.
    event.listen(engine.sync_engine, "connect", _on_connect)
    event.listen(engine.sync_engine, "begin", _on_begin)
    return engine


def _on_connect(dbapi_connection: DBAPIConnection, connection_record: ConnectionPoolEntry) -> None:
    """Configure each new connection (SQLAlchemy's documented recipe for aiosqlite)."""
    # The driver must not emit its own BEGIN: by default Python's sqlite3 starts a transaction
    # only before the first write, so a unit of work's reads would each run on their own.
    dbapi_connection.isolation_level = None
    cursor = dbapi_connection.cursor()
    # Write-ahead log: outside readers (a backup, the sqlite3 shell) and the app don't block
    # each other. The setting is stored in the file; setting it again is harmless.
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def _on_begin(connection: Connection) -> None:
    """Start every transaction by taking the database's write lock.

    SQLite has no row locks. A plain (DEFERRED) BEGIN would read first and upgrade to a writer
    at the first UPDATE, which fails with SQLITE_BUSY if another connection wrote meanwhile.
    IMMEDIATE takes the lock up front, so transactions run one at a time and never fail
    halfway; a waiting BEGIN IMMEDIATE retries until the busy timeout.
    """
    connection.exec_driver_sql("BEGIN IMMEDIATE")


async def create_schema(engine: AsyncEngine) -> None:
    """Create missing tables and stamp ``PRAGMA user_version = SCHEMA_VERSION`` on a new database.

    ``create_all`` never alters an existing table, so a database made by another version of
    this code is refused rather than used half-matching. (The first schema change brings
    Alembic for real migrations.)

    Raises:
        RuntimeError: If the database is stamped with another schema version.
    """
    async with engine.begin() as connection:  # one transaction: all of it, or nothing
        result = await connection.exec_driver_sql("PRAGMA user_version")
        version = result.scalar_one()
        if version not in (0, SCHEMA_VERSION):  # 0: a new, never stamped database
            raise RuntimeError(
                f"The database has schema version {version}, but this app needs version "
                f"{SCHEMA_VERSION}; it is not migrated automatically"
            )
        # run_sync: create_all is sync code; it runs on the connection's own thread of work.
        await connection.run_sync(Base.metadata.create_all)
        # A PRAGMA takes no bound parameters; SCHEMA_VERSION is our own int constant.
        await connection.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")


def session_maker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """The session factory, made once per engine (like JPA's EntityManagerFactory).

    expire_on_commit=False: nothing is read from a row after its commit anyway (every read
    builds a domain object at once), and expiring would make a later attribute access load
    lazily, which async SQLAlchemy can't do. Autoflush stays on: a query sees this session's
    own pending changes.
    """
    return async_sessionmaker(engine, expire_on_commit=False)
