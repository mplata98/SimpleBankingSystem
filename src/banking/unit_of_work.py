"""The Unit of Work interface: one all-or-nothing scope for a group of storage changes.

Used as ``async with uow:``. Inside the block, the repositories stage changes; when the block
exits normally they are committed together, and when it raises nothing is applied. It is the
async form of Java's try-with-resources, except that ``__aexit__`` also learns whether the block
failed (through ``exc_type``) and commits only if it did not.
"""

from collections.abc import Callable
from types import TracebackType
from typing import Protocol, Self

from banking.repositories import (
    AccountRepository,
    AuditLogRepository,
    ClientRepository,
    IdempotencyRepository,
    TransactionRepository,
    UserRepository,
)


class UnitOfWork(Protocol):
    """An all-or-nothing scope: ``async with uow:`` commits on normal exit, discards on error.

    The repositories are only available inside the block. Create one per operation.
    """

    # Read-only properties: callers can use uow.clients but cannot replace it.
    @property
    def clients(self) -> ClientRepository:
        """The clients, as seen by this unit of work (its staged changes included)."""
        ...

    @property
    def accounts(self) -> AccountRepository:
        """The accounts, as seen by this unit of work (its staged changes included)."""
        ...

    @property
    def transactions(self) -> TransactionRepository:
        """The ledger, as seen by this unit of work (its staged entries included)."""
        ...

    @property
    def users(self) -> UserRepository:
        """The user logins, as seen by this unit of work (its staged changes included)."""
        ...

    @property
    def idempotency(self) -> IdempotencyRepository:
        """The idempotency records, as seen by this unit of work (its staged ones included)."""
        ...

    @property
    def audit_log(self) -> AuditLogRepository:
        """The audit log, as seen by this unit of work (its staged entries included)."""
        ...

    async def __aenter__(self) -> Self:
        """Start the block with an empty set of staged changes.

        Raises:
            RuntimeError: If this unit of work is already active.
        """
        ...

    # Returns None, never True: a true value would swallow the block's exception.
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Commit the staged changes if the block exited normally, else discard them."""
        ...


# One unit of work per operation: a shared instance would mix the staged changes of concurrent
# operations. Bank (CR 05) holds one of these and calls it per operation. A plain function or a
# lambda fits; no factory class is needed.
type UnitOfWorkFactory = Callable[[], UnitOfWork]
