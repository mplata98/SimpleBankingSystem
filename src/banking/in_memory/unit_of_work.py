"""InMemoryStorage (the committed data) and InMemoryUnitOfWork (one all-or-nothing scope).

The two classes belong together: a unit of work stages its changes in a private, empty
InMemoryStorage and applies them to the shared one when its block exits normally.
"""

from dataclasses import dataclass, field
from types import TracebackType
from typing import Final, Self, override
from uuid import UUID

from banking.account import Account
from banking.audit import AuditEntry
from banking.client import Client
from banking.idempotency import IdempotencyRecord
from banking.in_memory.account_repository import InMemoryAccountRepository
from banking.in_memory.audit_log_repository import InMemoryAuditLogRepository
from banking.in_memory.client_repository import InMemoryClientRepository
from banking.in_memory.idempotency_repository import InMemoryIdempotencyRepository
from banking.in_memory.transaction_repository import InMemoryTransactionRepository
from banking.in_memory.user_repository import InMemoryUserRepository
from banking.repositories import (
    AccountRepository,
    AuditLogRepository,
    ClientRepository,
    IdempotencyRepository,
    TransactionRepository,
    UserRepository,
)
from banking.transaction import Transaction
from banking.user import User


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class InMemoryStorage:
    """The committed data: what a database would hold. Lost on restart."""

    # frozen=True stops rebinding (storage.clients = {}), not mutating the dicts: like Java's
    # `private final Map<...>`, the reference is final, the map is not. apply() relies on that.
    clients: dict[UUID, Client] = field(default_factory=dict)
    accounts: dict[UUID, Account] = field(default_factory=dict)
    transactions: dict[UUID, Transaction] = field(default_factory=dict)
    users: dict[UUID, User] = field(default_factory=dict)
    # Keyed by (user ID, idempotency key): keys are scoped per user (CR 12).
    idempotency: dict[tuple[UUID, str], IdempotencyRecord] = field(default_factory=dict)
    audit_log: dict[UUID, AuditEntry] = field(default_factory=dict)
    # A staging area's pending user deletes (CR 15, tombstones). Always empty in the
    # committed storage: apply() turns them into removals and never copies the set.
    deleted_users: set[UUID] = field(default_factory=set)

    def apply(self, changes: "InMemoryStorage") -> None:
        """Copy every entry of ``changes`` into this storage, then remove its deleted users.

        Plain dict updates with no ``await`` and no validation: nothing can fail halfway, and no
        other coroutine can run in between, so a commit is all or nothing. It is an upsert, so
        writers of the same record must be serialised (Bank: every write to a client or its
        login holds the client's lock): a stale update committed after a delete would bring
        the deleted user back.
        """
        self.clients.update(changes.clients)
        self.accounts.update(changes.accounts)
        self.transactions.update(changes.transactions)
        self.users.update(changes.users)
        # After the update, not before: a user staged and deleted in the same block (if it
        # was ever left staged) must not be committed.
        for user_id in changes.deleted_users:
            # pop with a default, never del: apply() must not be able to fail halfway.
            self.users.pop(user_id, None)
        self.idempotency.update(changes.idempotency)
        self.audit_log.update(changes.audit_log)

    @override
    def __repr__(self) -> str:
        # Counts, never contents: client names are personal data, and reprs end up in logs.
        return (
            f"InMemoryStorage(clients={len(self.clients)}, accounts={len(self.accounts)}, "
            f"transactions={len(self.transactions)}, users={len(self.users)}, "
            f"idempotency={len(self.idempotency)}, audit_log={len(self.audit_log)})"
        )


class InMemoryUnitOfWork:
    """Unit of work over an InMemoryStorage: writes are staged and applied on normal exit.

    Use one per operation, as ``async with InMemoryUnitOfWork(storage) as uow:``.
    """

    def __init__(self, storage: InMemoryStorage) -> None:
        self._storage: Final = storage
        # Set in __aenter__ and cleared in __aexit__ (not Final: Final can only be set once).
        self._staging: InMemoryStorage | None = None
        self._clients: InMemoryClientRepository | None = None
        self._accounts: InMemoryAccountRepository | None = None
        self._transactions: InMemoryTransactionRepository | None = None
        self._users: InMemoryUserRepository | None = None
        self._idempotency: InMemoryIdempotencyRepository | None = None
        self._audit_log: InMemoryAuditLogRepository | None = None

    # The properties return the Protocol types, not InMemoryClientRepository: each
    # `return self._clients` is then where mypy checks that the class satisfies its Protocol.

    @property
    def clients(self) -> ClientRepository:
        """The clients, as seen by this unit of work (its staged changes included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._clients is None:
            raise RuntimeError("Use the repositories inside 'async with uow:'")
        return self._clients

    @property
    def accounts(self) -> AccountRepository:
        """The accounts, as seen by this unit of work (its staged changes included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._accounts is None:
            raise RuntimeError("Use the repositories inside 'async with uow:'")
        return self._accounts

    @property
    def transactions(self) -> TransactionRepository:
        """The ledger, as seen by this unit of work (its staged entries included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._transactions is None:
            raise RuntimeError("Use the repositories inside 'async with uow:'")
        return self._transactions

    @property
    def users(self) -> UserRepository:
        """The user logins, as seen by this unit of work (its staged changes included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._users is None:
            raise RuntimeError("Use the repositories inside 'async with uow:'")
        return self._users

    @property
    def idempotency(self) -> IdempotencyRepository:
        """The idempotency records, as seen by this unit of work (its staged ones included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._idempotency is None:
            raise RuntimeError("Use the repositories inside 'async with uow:'")
        return self._idempotency

    @property
    def audit_log(self) -> AuditLogRepository:
        """The audit log, as seen by this unit of work (its staged entries included).

        Raises:
            RuntimeError: If used outside an ``async with`` block.
        """
        if self._audit_log is None:
            raise RuntimeError("Use the repositories inside 'async with uow:'")
        return self._audit_log

    async def __aenter__(self) -> Self:
        """Start the block with an empty staging area.

        Raises:
            RuntimeError: If this unit of work is already active.
        """
        if self._staging is not None:
            # A shared instance would mix the staged changes of concurrent operations, and one
            # operation's error would discard the other's work. Fail loudly instead.
            raise RuntimeError("InMemoryUnitOfWork is already active; create one per operation")
        # A second, empty InMemoryStorage: the repositories write here, apply() copies it over.
        staging = InMemoryStorage()
        self._staging = staging
        self._clients = InMemoryClientRepository(
            committed=self._storage.clients, staged=staging.clients
        )
        self._accounts = InMemoryAccountRepository(
            committed=self._storage.accounts, staged=staging.accounts
        )
        self._transactions = InMemoryTransactionRepository(
            committed=self._storage.transactions, staged=staging.transactions
        )
        self._users = InMemoryUserRepository(
            committed=self._storage.users, staged=staging.users, deleted=staging.deleted_users
        )
        self._idempotency = InMemoryIdempotencyRepository(
            committed=self._storage.idempotency, staged=staging.idempotency
        )
        self._audit_log = InMemoryAuditLogRepository(
            committed=self._storage.audit_log, staged=staging.audit_log
        )
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Commit the staged changes if the block exited normally, else discard them.

        Any exception discards them, including ``asyncio.CancelledError`` (a ``BaseException``).
        Returning None (never True) lets the exception propagate to the caller.
        """
        try:
            # `is not None` only narrows the type for mypy: __aenter__ always sets the staging.
            if exc_type is None and self._staging is not None:
                self._storage.apply(self._staging)
        finally:
            # Discarding is just forgetting the staging area; the instance can be entered again.
            self._staging = None
            self._clients = None
            self._accounts = None
            self._transactions = None
            self._users = None
            self._idempotency = None
            self._audit_log = None

    # No __str__ on these infrastructure classes: they have no user-facing text, so str()
    # falls back to __repr__.
    @override
    def __repr__(self) -> str:
        return f"InMemoryUnitOfWork(active={self._staging is not None})"
