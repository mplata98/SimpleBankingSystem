"""InMemoryTransactionRepository: the append-only ledger, seen through one unit of work."""

import dataclasses
from collections import ChainMap
from datetime import datetime
from typing import Final, override
from uuid import UUID

from banking.exceptions import TransactionNotFoundError
from banking.transaction import Transaction


class InMemoryTransactionRepository:
    """TransactionRepository over committed data plus this unit of work's staged changes.

    Append-only, with one exception (redact_client_name, for a hard close): there is
    deliberately no general update or delete. Transactions are frozen, so they are stored and
    returned as they are, without copies.
    """

    def __init__(
        self, *, committed: dict[UUID, Transaction], staged: dict[UUID, Transaction]
    ) -> None:
        # ChainMap: lookups try `staged` first, then `committed`; writes go to `staged` only.
        self._view: Final = ChainMap(staged, committed)

    async def append(self, transaction: Transaction) -> None:
        """Stage a new ledger entry.

        Raises:
            TypeError: If transaction is not a Transaction.
            ValueError: If a transaction with this ID is already in the ledger.
        """
        if not isinstance(transaction, Transaction):
            raise TypeError(f"transaction must be a Transaction, not {type(transaction).__name__}")
        if transaction.id in self._view:
            raise ValueError(f"Transaction {transaction.id} is already in the ledger")
        self._view[transaction.id] = transaction

    async def get(self, transaction_id: UUID) -> Transaction:
        """Return the ledger entry (frozen, so not a copy); staged entries included.

        Raises:
            TransactionNotFoundError: If no transaction has this ID.
        """
        try:
            return self._view[transaction_id]
        except KeyError:
            raise TransactionNotFoundError(transaction_id) from None

    async def list_by_account(
        self,
        account_id: UUID,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[Transaction]:
        """Return the account's transactions, oldest first, within ``[start, end)``.

        Each bound is optional. The range is half-open: a transaction exactly at ``start`` is
        included, one exactly at ``end`` is not, so consecutive ranges never overlap. Equal
        timestamps keep the order they were appended in.

        Raises:
            TypeError: If a bound is not a datetime.
            ValueError: If a bound is naive (no time zone), or start is after end.
        """
        # Checked up front, not left to the comparisons below: with an empty ledger nothing
        # would be compared, and a naive bound would be accepted silently.
        _check_bound("start", start)
        _check_bound("end", end)
        if start is not None and end is not None and start > end:
            raise ValueError(f"start must not be after end, got {start} and {end}")
        matching = [
            transaction
            for transaction in self._view.values()
            if transaction.account_id == account_id
            and (start is None or transaction.timestamp >= start)
            and (end is None or transaction.timestamp < end)
        ]
        # sorted() is stable: equal timestamps keep their append order. A new list, so callers
        # cannot change the ledger through it.
        return sorted(matching, key=lambda transaction: transaction.timestamp)

    async def redact_client_name(self, client_id: UUID, *, placeholder: str) -> None:
        """Stage the client's entries with client_name replaced by placeholder.

        Only client_name changes; no entry is added or removed. Entries that already show the
        placeholder are left alone. Only a hard close calls it.

        Raises:
            TypeError: If client_id is not a UUID or placeholder is not a str.
        """
        if not isinstance(client_id, UUID):
            raise TypeError(f"client_id must be a UUID, not {type(client_id).__name__}")
        if not isinstance(placeholder, str):
            raise TypeError(f"placeholder must be a str, not {type(placeholder).__name__}")
        # list(): a snapshot of the entries, because the loop writes into the view it reads.
        for entry in list(self._view.values()):
            if entry.client_id == client_id and entry.client_name != placeholder:
                # replace() builds a new frozen Transaction from every field of the old one
                # (the ID included) except the one named. Written to the staged layer, it
                # shadows the committed entry; apply() replaces that entry on commit.
                self._view[entry.id] = dataclasses.replace(entry, client_name=placeholder)

    @override
    def __repr__(self) -> str:
        # Counts, never contents: entries hold client names (personal data).
        staged = len(self._view.maps[0])  # maps[0] is the writable layer: the staged dict
        return f"InMemoryTransactionRepository(transactions={len(self._view)}, staged={staged})"


def _check_bound(name: str, bound: datetime | None) -> None:
    """Raise if a date-range bound is not None or a timezone-aware datetime.

    Raises:
        TypeError: If bound is not a datetime (a plain ``date`` included).
        ValueError: If bound is naive.
    """
    if bound is None:
        return
    if not isinstance(bound, datetime):
        raise TypeError(f"{name} must be a datetime, not {type(bound).__name__}")
    # The datetime docs' definition of "aware": utcoffset() returns a value. Aware datetimes in
    # different zones compare as instants, so any zone works.
    if bound.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware, got {bound!r}")
