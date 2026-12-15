"""SqliteTransactionRepository: the ledger in the ``transactions`` table, through one session."""

from datetime import datetime
from typing import Final, override
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from banking.exceptions import TransactionNotFoundError
from banking.money import Money
from banking.sqlite.models import TransactionRow
from banking.transaction import Transaction, check_period_bounds


class SqliteTransactionRepository:
    """TransactionRepository over one AsyncSession (one unit of work's transaction).

    Append-only, with one exception (redact_client_name, for a hard close): there is
    deliberately no general update or delete.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session: Final = session

    async def append(self, transaction: Transaction) -> None:
        """Stage a new ledger entry.

        Raises:
            TypeError: If transaction is not a Transaction.
            ValueError: If a transaction with this ID is already in the ledger.
        """
        if not isinstance(transaction, Transaction):
            raise TypeError(f"transaction must be a Transaction, not {type(transaction).__name__}")
        if await self._row(transaction.id) is not None:
            raise ValueError(f"Transaction {transaction.id} is already in the ledger")
        self._session.add(
            TransactionRow(
                id=transaction.id,
                account_id=transaction.account_id,
                client_id=transaction.client_id,
                client_name=transaction.client_name,
                type=transaction.type,
                amount=transaction.amount.amount,
                balance_after=transaction.balance_after.amount,
                # One column for both: Transaction guarantees they share the currency.
                currency=transaction.amount.currency,
                timestamp=transaction.timestamp,
                performed_by=transaction.performed_by,
                transfer_id=transaction.transfer_id,
                title=transaction.title,
            )
        )

    async def get(self, transaction_id: UUID) -> Transaction:
        """Return the ledger entry; staged entries included.

        Raises:
            TransactionNotFoundError: If no transaction has this ID.
        """
        row = await self._row(transaction_id)
        if row is None:
            raise TransactionNotFoundError(transaction_id)
        return _to_transaction(row)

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
        # Before any SQL: inside a query, UtcDateTime's own check would arrive wrapped in a
        # StatementError instead of the ValueError the Protocol promises.
        check_period_bounds(start, end)
        query = select(TransactionRow).where(TransactionRow.account_id == account_id)
        if start is not None:
            query = query.where(TransactionRow.timestamp >= start)
        if end is not None:
            query = query.where(TransactionRow.timestamp < end)
        # seq breaks ties in append order: the explicit ORDER BY is the contract, not luck.
        rows = await self._session.scalars(
            query.order_by(TransactionRow.timestamp, TransactionRow.seq)
        )
        return [_to_transaction(row) for row in rows]

    async def redact_client_name(self, client_id: UUID, *, placeholder: str) -> None:
        """Stage the client's entries with client_name replaced by placeholder.

        One UPDATE statement. Only client_name changes; no entry is added or removed, and seq
        (the append order) stays. Entries that already show the placeholder are left alone.
        Only a hard close calls it.

        Raises:
            TypeError: If client_id is not a UUID or placeholder is not a str.
        """
        if not isinstance(client_id, UUID):
            raise TypeError(f"client_id must be a UUID, not {type(client_id).__name__}")
        if not isinstance(placeholder, str):
            raise TypeError(f"placeholder must be a str, not {type(placeholder).__name__}")
        # An ORM-enabled UPDATE: it flushes this session's pending entries first, so entries
        # appended in this block are redacted too, and it updates the rows already loaded.
        await self._session.execute(
            update(TransactionRow)
            .where(
                TransactionRow.client_id == client_id,
                TransactionRow.client_name != placeholder,
            )
            .values(client_name=placeholder)
        )

    async def _row(self, transaction_id: UUID) -> TransactionRow | None:
        """The entry's row, or None (a select, so this session's changes are flushed first)."""
        return await self._session.scalar(
            select(TransactionRow).where(TransactionRow.id == transaction_id)
        )

    @override
    def __repr__(self) -> str:
        return "SqliteTransactionRepository()"


def _to_transaction(row: TransactionRow) -> Transaction:
    """A new Transaction from its row; its __post_init__ checks the timestamp and currencies."""
    return Transaction(
        id=row.id,
        account_id=row.account_id,
        client_id=row.client_id,
        client_name=row.client_name,
        type=row.type,
        amount=Money(row.amount, row.currency),
        timestamp=row.timestamp,
        balance_after=Money(row.balance_after, row.currency),
        performed_by=row.performed_by,
        transfer_id=row.transfer_id,
        title=row.title,
    )
