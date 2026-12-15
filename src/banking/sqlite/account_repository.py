"""SqliteAccountRepository: accounts in the ``accounts`` table, seen through one session."""

from typing import Final, override
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from banking.account import Account
from banking.exceptions import AccountNotFoundError
from banking.money import Money
from banking.sqlite.models import AccountRow


class SqliteAccountRepository:
    """AccountRepository over one AsyncSession (one unit of work's transaction).

    Rows stay inside; callers get new Account objects, rebuilt with Account.restore() from
    the stored balance (the ledger is not replayed).
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session: Final = session
        # The rows this transaction has read or added, by ID. The session's identity map holds
        # rows only weakly: once get() has turned a row into an Account, nothing refers to the row,
        # so Python frees it, and update()'s select would load it afresh with the *current*
        # version. The optimistic check would then compare a version with itself. Holding the
        # rows here keeps the version that was read, for as long as the unit of work lasts.
        self._rows: Final[dict[UUID, AccountRow]] = {}

    async def add(self, account: Account) -> None:
        """Stage a new account.

        Raises:
            TypeError: If account is not an Account.
            ValueError: If an account with this ID is already stored.
        """
        _require_account(account)
        if await self._row(account.id) is not None:
            raise ValueError(f"Account {account.id} already exists")
        row = AccountRow(
            id=account.id,
            client_id=account.client_id,
            currency=account.currency,
            balance=account.balance.amount,
            status=account.status,
        )
        self._session.add(row)
        self._rows[row.id] = row

    async def get(self, account_id: UUID) -> Account:
        """Return a copy of the account.

        Raises:
            AccountNotFoundError: If no account has this ID.
        """
        row = await self._row(account_id)
        if row is None:
            raise AccountNotFoundError(account_id)
        return _to_account(row)

    async def update(self, account: Account) -> None:
        """Stage the account's new state (replaces the stored one).

        The row read by an earlier get() in this transaction still holds the version read
        then, so the flush updates it only if nobody else changed it meanwhile
        (StaleDataError otherwise).

        Raises:
            TypeError: If account is not an Account.
            AccountNotFoundError: If no account has this ID.
        """
        _require_account(account)
        row = await self._row(account.id)
        if row is None:
            raise AccountNotFoundError(account.id)
        # id, client_id and currency are Final on Account: only these two can change.
        row.balance = account.balance.amount
        row.status = account.status

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        """Return copies of the client's accounts, in the order they were added.

        An unknown client, or one without accounts, gives an empty list: checking that the
        client exists is the caller's job (Bank).
        """
        rows = await self._session.scalars(
            select(AccountRow).where(AccountRow.client_id == client_id).order_by(AccountRow.seq)
        )
        return [_to_account(self._keep(row)) for row in rows]

    async def _row(self, account_id: UUID) -> AccountRow | None:
        """The account's row, or None (a select, so this session's changes are flushed first)."""
        row = await self._session.scalar(select(AccountRow).where(AccountRow.id == account_id))
        return None if row is None else self._keep(row)

    def _keep(self, row: AccountRow) -> AccountRow:
        """Hold on to a row read in this transaction (see __init__), and return it."""
        self._rows[row.id] = row
        return row

    @override
    def __repr__(self) -> str:
        return "SqliteAccountRepository()"


def _to_account(row: AccountRow) -> Account:
    """A new Account from its row: every read hands out its own copy."""
    return Account.restore(
        id=row.id,
        client_id=row.client_id,
        currency=row.currency,
        balance=Money(row.balance, row.currency),
        status=row.status,
    )


def _require_account(account: Account) -> None:
    """Raise TypeError if ``account`` is not an Account (guards untyped callers)."""
    if not isinstance(account, Account):
        raise TypeError(f"account must be an Account, not {type(account).__name__}")
