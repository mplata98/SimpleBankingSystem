"""Storage interfaces (repositories) for clients, accounts, the transaction ledger and users.

These are ``typing.Protocol`` classes: structural interfaces. An implementation conforms by
having matching methods, without inheriting from them (no ``implements``). mypy checks the match
wherever an implementation is used as one of these types. In this package that is
``banking.in_memory.unit_of_work``; a database implementation could be added later.

Repositories are reached through a unit of work (``uow.clients``), never on their own: writes
are staged there and committed together (see ``banking.unit_of_work``).
"""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from banking.account import Account
from banking.client import Client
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
    """The ledger: append-only. There is deliberately no update or delete."""

    async def append(self, transaction: Transaction) -> None:
        """Stage a new ledger entry.

        Raises:
            TypeError: If transaction is not a Transaction.
            ValueError: If a transaction with this ID is already in the ledger.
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


class UserRepository(Protocol):
    """Stores user logins. Implementations hand out copies.

    There is no update() yet: nothing changes a stored user until CR 14 disables logins.
    """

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
