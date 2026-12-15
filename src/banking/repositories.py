"""Storage interfaces (repositories): clients, accounts, ledger, users, idempotency, audit log.

These are ``typing.Protocol`` classes: structural interfaces. An implementation conforms by
having matching methods, without inheriting from them (no ``implements``). mypy checks the match
wherever an implementation is used as one of these types: in ``banking.in_memory.unit_of_work``
and ``banking.sqlite.unit_of_work`` (CR 16), the two implementations. The same contract tests
(tests/shared/) run against both.

Repositories are reached through a unit of work (``uow.clients``), never on their own: writes
are staged there and committed together (see ``banking.unit_of_work``).
"""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from banking.account import Account
from banking.audit import AuditEntry
from banking.client import Client
from banking.idempotency import IdempotencyRecord
from banking.transaction import Transaction
from banking.user import User


class ClientRepository(Protocol):
    """Stores clients. Implementations hand out copies: change one, then call update()."""

    async def add(self, client: Client) -> None:
        """Stage a new client.

        Raises:
            TypeError: If client is not a Client.
            ValueError: If a client with this ID is already stored.
        """
        ...

    async def get(self, client_id: UUID) -> Client:
        """Return a copy of the client.

        Raises:
            ClientNotFoundError: If no client has this ID.
        """
        ...

    async def update(self, client: Client) -> None:
        """Stage the client's new state (replaces the stored one).

        Raises:
            TypeError: If client is not a Client.
            ClientNotFoundError: If no client has this ID.
        """
        ...

    async def list_all(self) -> list[Client]:
        """Return copies of all clients, in the order they were added."""
        ...


class AccountRepository(Protocol):
    """Stores accounts. Implementations hand out copies: change one, then call update()."""

    async def add(self, account: Account) -> None:
        """Stage a new account.

        Raises:
            TypeError: If account is not an Account.
            ValueError: If an account with this ID is already stored.
        """
        ...

    async def get(self, account_id: UUID) -> Account:
        """Return a copy of the account.

        Raises:
            AccountNotFoundError: If no account has this ID.
        """
        ...

    async def update(self, account: Account) -> None:
        """Stage the account's new state (replaces the stored one).

        Raises:
            TypeError: If account is not an Account.
            AccountNotFoundError: If no account has this ID.
        """
        ...

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        """Return copies of the client's accounts, in the order they were added.

        An unknown client, or one without accounts, gives an empty list.
        """
        ...


class TransactionRepository(Protocol):
    """The ledger: append-only, with one exception.

    Entries are never deleted, and no field of an entry ever changes, except that a hard
    close (CR 15) redacts a client's name snapshots with redact_client_name(). There is
    deliberately no general update or delete.
    """

    async def append(self, transaction: Transaction) -> None:
        """Stage a new ledger entry.

        Raises:
            TypeError: If transaction is not a Transaction.
            ValueError: If a transaction with this ID is already in the ledger.
        """
        ...

    async def get(self, transaction_id: UUID) -> Transaction:
        """Return the ledger entry (frozen, so not a copy).

        Raises:
            TransactionNotFoundError: If no transaction has this ID.
        """
        ...

    async def list_by_account(
        self,
        account_id: UUID,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[Transaction]:
        """Return the account's transactions, oldest first, within ``[start, end)``.

        Each bound is optional. The range is half-open: a transaction exactly at ``start`` is
        included, one exactly at ``end`` is not. Equal timestamps keep their append order.

        Raises:
            TypeError: If a bound is not a datetime.
            ValueError: If a bound is naive (no time zone), or start is after end.
        """
        ...

    async def redact_client_name(self, client_id: UUID, *, placeholder: str) -> None:
        """Stage the client's entries with client_name replaced by placeholder.

        Only client_name changes: ID, account, type, amount, timestamp, balance_after,
        performed_by, transfer_id and title are kept, and no entry is added or removed.
        Entries that already show the placeholder are left alone; a client without
        entries stages nothing. Only a hard close calls it.

        Raises:
            TypeError: If client_id is not a UUID or placeholder is not a str.
        """
        ...


class UserRepository(Protocol):
    """Stores user logins. Implementations hand out copies: change one, then call update()."""

    async def add(self, user: User) -> None:
        """Stage a new user.

        Raises:
            TypeError: If user is not a User.
            ValueError: If a user with this ID is already stored.
            UsernameTakenError: If another user already has this username.
        """
        ...

    async def get(self, user_id: UUID) -> User:
        """Return a copy of the user.

        Raises:
            UserNotFoundError: If no user has this ID.
        """
        ...

    async def get_by_username(self, username: str) -> User:
        """Return a copy of the user with exactly this (lower-case) username.

        Raises:
            UserNotFoundError: If no user has this username.
        """
        ...

    async def update(self, user: User) -> None:
        """Stage the user's new state (replaces the stored one).

        Raises:
            TypeError: If user is not a User.
            UserNotFoundError: If no user has this ID.
        """
        ...

    async def get_by_client(self, client_id: UUID) -> User | None:
        """Return a copy of the client's customer login, or None if the client has none.

        None rather than an error, like IdempotencyRepository.get: an anonymised client has no
        login, which is normal. (And UserNotFoundError means 401 at the API.)
        """
        ...

    async def delete(self, user_id: UUID) -> None:
        """Stage the user's removal: no lookup in this unit of work finds it any more.

        Only a hard close (CR 15) deletes a login. Its username becomes free. Callers must
        serialise every write to this user (Bank: the client's lock): an update staged
        elsewhere and committed after the delete would restore the user.

        Raises:
            TypeError: If user_id is not a UUID.
            UserNotFoundError: If no user has this ID.
        """
        ...


class IdempotencyRepository(Protocol):
    """Remembers keyed requests, per user (CR 12). Records are replaced, never deleted.

    Expiry is Bank's business (it owns the clock): get() returns expired records too.
    """

    async def get(self, user_id: UUID, key: str) -> IdempotencyRecord | None:
        """Return the user's record for key, or None if there is none.

        None rather than an error, unlike the other get()s: "no record" is the normal case on
        almost every request.
        """
        ...

    async def save(self, record: IdempotencyRecord) -> None:
        """Stage the record, replacing any record of the same user and key.

        Raises:
            TypeError: If record is not an IdempotencyRecord.
        """
        ...


class AuditLogRepository(Protocol):
    """The audit log: strictly append-only, no update or delete, ever (unlike the ledger,
    whose name snapshots a hard close redacts)."""

    async def append(self, entry: AuditEntry) -> None:
        """Stage a new entry.

        Raises:
            TypeError: If entry is not an AuditEntry.
            ValueError: If an entry with this ID is already in the log.
        """
        ...

    async def list_newest_first(self, *, limit: int, offset: int) -> list[AuditEntry]:
        """Return at most ``limit`` entries after skipping ``offset``, newest first.

        Newest by timestamp; equal timestamps list the later-stored entry first (committed
        entries in commit order, then this unit of work's staged ones). Expects limit >= 1 and
        offset >= 0 (Bank checks).
        """
        ...

    async def count(self) -> int:
        """Return the number of entries (this unit of work's staged ones included)."""
        ...
