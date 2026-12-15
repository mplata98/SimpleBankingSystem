"""SqliteUnitOfWork: one all-or-nothing scope, mapped onto one database transaction."""

from types import TracebackType
from typing import Final, Self, override

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from banking.repositories import (
    AccountRepository,
    AuditLogRepository,
    ClientRepository,
    IdempotencyRepository,
    TransactionRepository,
    UserRepository,
)
from banking.sqlite.account_repository import SqliteAccountRepository
from banking.sqlite.audit_log_repository import SqliteAuditLogRepository
from banking.sqlite.client_repository import SqliteClientRepository
from banking.sqlite.idempotency_repository import SqliteIdempotencyRepository
from banking.sqlite.transaction_repository import SqliteTransactionRepository
from banking.sqlite.user_repository import SqliteUserRepository

_OUTSIDE_BLOCK: Final = "Use the repositories inside 'async with uow:'"


class SqliteUnitOfWork:
    """Unit of work over one AsyncSession: one ``BEGIN IMMEDIATE`` ... ``COMMIT`` / ``ROLLBACK``.

    Use one per operation, as ``async with SqliteUnitOfWork(sessions) as uow:``. The block is
    the transaction boundary, like a method annotated with Java's ``@Transactional``, but
    visible in the code.
    """

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions: Final = sessions
        # Set in __aenter__ and cleared in __aexit__ (not Final: Final can only be set once).
        self._session: AsyncSession | None = None
        self._clients: SqliteClientRepository | None = None
        self._accounts: SqliteAccountRepository | None = None
        self._transactions: SqliteTransactionRepository | None = None
        self._users: SqliteUserRepository | None = None
        self._idempotency: SqliteIdempotencyRepository | None = None
        self._audit_log: SqliteAuditLogRepository | None = None

    # The properties return the Protocol types: each `return` is where mypy checks that a
    # Sqlite*Repository satisfies its Protocol.

    @property
    def clients(self) -> ClientRepository:
        """The clients, as seen by this transaction (its own changes included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._clients is None:
            raise RuntimeError(_OUTSIDE_BLOCK)
        return self._clients

    @property
    def accounts(self) -> AccountRepository:
        """The accounts, as seen by this transaction (its own changes included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._accounts is None:
            raise RuntimeError(_OUTSIDE_BLOCK)
        return self._accounts

    @property
    def transactions(self) -> TransactionRepository:
        """The ledger, as seen by this transaction (its own entries included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._transactions is None:
            raise RuntimeError(_OUTSIDE_BLOCK)
        return self._transactions

    @property
    def users(self) -> UserRepository:
        """The user logins, as seen by this transaction (its own changes included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._users is None:
            raise RuntimeError(_OUTSIDE_BLOCK)
        return self._users

    @property
    def idempotency(self) -> IdempotencyRepository:
        """The idempotency records, as seen by this transaction (its own ones included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._idempotency is None:
            raise RuntimeError(_OUTSIDE_BLOCK)
        return self._idempotency

    @property
    def audit_log(self) -> AuditLogRepository:
        """The audit log, as seen by this transaction (its own entries included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._audit_log is None:
            raise RuntimeError(_OUTSIDE_BLOCK)
        return self._audit_log

    async def __aenter__(self) -> Self:
        """Open a session. No SQL runs yet: the transaction begins at the first statement.

        Raises:
            RuntimeError: If this unit of work is already active.
        """
        if self._session is not None:
            raise RuntimeError("SqliteUnitOfWork is already active; create one per operation")
        session = self._sessions()
        self._session = session
        # Every repository shares the one session: one transaction, one identity map.
        self._clients = SqliteClientRepository(session)
        self._accounts = SqliteAccountRepository(session)
        self._transactions = SqliteTransactionRepository(session)
        self._users = SqliteUserRepository(session)
        self._idempotency = SqliteIdempotencyRepository(session)
        self._audit_log = SqliteAuditLogRepository(session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Commit if the block exited normally, else roll back; always close the session.

        A commit can fail too (on SQLite: a lock timeout, a unique index, a stale version). The
        error then propagates, and closing the session rolls the transaction back.

        Raises:
            RuntimeError: If called without __aenter__ (a bug: use ``async with``).
        """
        session = self._session
        if session is None:
            raise RuntimeError("SqliteUnitOfWork is not active; use it in 'async with'")
        try:
            if exc_type is None:
                await session.commit()
            else:
                await session.rollback()
        finally:
            # Forget the session first, so the instance can be entered again whatever close()
            # does; close() returns the connection to the pool.
            self._session = None
            self._clients = None
            self._accounts = None
            self._transactions = None
            self._users = None
            self._idempotency = None
            self._audit_log = None
            await session.close()

    # No __str__, as on InMemoryUnitOfWork: str() falls back to __repr__.
    @override
    def __repr__(self) -> str:
        # Whether it is active, never the URL or the file path.
        return f"SqliteUnitOfWork(active={self._session is not None})"
