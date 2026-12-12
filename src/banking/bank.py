"""Bank: the async service that callers use to manage clients and accounts."""

from typing import Final, override
from uuid import UUID

from banking.account import Account
from banking.client import Client
from banking.money import Currency, Money
from banking.transaction import SYSTEM_USER_ID, Clock, utc_now
from banking.unit_of_work import UnitOfWorkFactory


class Bank:
    """The bank's operations on clients and accounts.

    Every method runs in its own unit of work: all of its changes are stored together, or none
    are. Returned clients and accounts are snapshots: changing one changes nothing stored; call a
    Bank method instead.
    """

    def __init__(self, *, new_uow: UnitOfWorkFactory, clock: Clock = utc_now) -> None:
        # Dependency injection without a framework: the composition root (tests, CR 09's
        # lifespan) passes in how to reach storage and what time it is. Keyword-only, because
        # both are callables and easy to swap positionally.
        self._new_uow: Final = new_uow
        self._clock: Final = clock

    async def create_client(self, name: str) -> Client:
        """Register a new client and return it.

        Raises:
            TypeError: If name is not a str.
            InvalidClientNameError: If name is empty after stripping or too long.
        """
        # Validate first, outside the unit of work: if the name is invalid, nothing was started.
        client = Client(name)
        async with self._new_uow() as uow:
            await uow.clients.add(client)  # stores a deep copy
        # Committed when the block exited. Returning our own object is safe: storage has a copy.
        return client

    async def get_client(self, client_id: UUID) -> Client:
        """Return the client.

        Raises:
            TypeError: If client_id is not a UUID.
            ClientNotFoundError: If no client has this ID.
        """
        _require_uuid(client_id, "client_id")
        # A read-only block: nothing is staged, so its commit is a no-op. `return` inside the
        # block type-checks because UnitOfWork.__aexit__ returns None (it never swallows errors).
        async with self._new_uow() as uow:
            return await uow.clients.get(client_id)

    async def list_clients(self) -> list[Client]:
        """Return all registered clients, in the order they were created."""
        async with self._new_uow() as uow:
            return await uow.clients.list_all()

    async def rename_client(self, client_id: UUID, new_name: str) -> Client:
        """Change the client's name and return the client.

        Transactions recorded earlier keep the old name (their client_name is a snapshot).

        Raises:
            TypeError: If client_id is not a UUID, or new_name is not a str.
            ClientNotFoundError: If no client has this ID.
            InvalidClientNameError: If new_name is empty after stripping or too long. The old
                name is kept.
        """
        _require_uuid(client_id, "client_id")
        async with self._new_uow() as uow:
            client = await uow.clients.get(client_id)  # a private copy
            client.rename(new_name)  # may raise: nothing is staged yet
            await uow.clients.update(client)
        return client

    async def open_account(
        self, client_id: UUID, currency: Currency, initial_balance: Money
    ) -> Account:
        """Open an account for the client and return it.

        A positive initial balance is recorded as an opening DEPOSIT, stored in the same unit of
        work as the account. The client is looked up before the currency and initial balance
        are checked, so an unknown client is reported first.

        Raises:
            TypeError: If client_id is not a UUID, currency is not a Currency, or
                initial_balance is not Money.
            ValueError: If the clock does not return a UTC datetime.
            ClientNotFoundError: If no client has this ID.
            CurrencyMismatchError: If initial_balance is not in ``currency``.
            InvalidAmountError: If initial_balance is negative.
        """
        _require_uuid(client_id, "client_id")
        # One block for both writes: the account and its opening DEPOSIT are stored together or
        # not at all, so the balance always equals the sum of the account's ledger entries.
        async with self._new_uow() as uow:
            client = await uow.clients.get(client_id)  # the owner, for the name snapshot
            # Until CR 11 adds logged-in users, the system user performs the opening deposit.
            account, opening = Account.open(
                client, currency, initial_balance, performed_by=SYSTEM_USER_ID, clock=self._clock
            )
            await uow.accounts.add(account)
            if opening is not None:  # None for a zero initial balance
                await uow.transactions.append(opening)
        return account

    async def get_account(self, account_id: UUID) -> Account:
        """Return the account.

        Raises:
            TypeError: If account_id is not a UUID.
            AccountNotFoundError: If no account has this ID.
        """
        _require_uuid(account_id, "account_id")
        async with self._new_uow() as uow:
            return await uow.accounts.get(account_id)

    async def list_accounts(self, client_id: UUID) -> list[Account]:
        """Return the client's accounts, in the order they were opened (empty if none).

        Raises:
            TypeError: If client_id is not a UUID.
            ClientNotFoundError: If no client has this ID.
        """
        _require_uuid(client_id, "client_id")
        async with self._new_uow() as uow:
            # The repository returns [] for an unknown client; Bank checks the reference, so a
            # wrong ID is an error instead of an empty list.
            await uow.clients.get(client_id)
            return await uow.accounts.list_by_client(client_id)

    # No __str__: Bank has no user-facing text, so str() falls back to __repr__. The repr shows
    # the dependencies, not counts: counting would need an await, and __repr__ can't await.
    @override
    def __repr__(self) -> str:
        return f"Bank(new_uow={self._new_uow!r}, clock={self._clock!r})"


def _require_uuid(value: UUID, name: str) -> None:
    """Raise TypeError if ``value`` is not a UUID (guards untyped callers: JSON, REPL)."""
    if not isinstance(value, UUID):
        raise TypeError(f"{name} must be a UUID, not {type(value).__name__}")
