"""Response schema of ledger entries: deposits, withdrawals and both sides of a transfer."""

from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import BaseModel

from banking.api.schemas.money import MoneyOut
from banking.transaction import Transaction, TransactionType


class TransactionOut(BaseModel):
    """One ledger entry in responses: amounts as MoneyOut, the time in UTC (ISO 8601, "Z").

    A response schema is an allow-list: client_name (personal data), client_id and performed_by
    are left out on purpose. Adding a field later doesn't break clients; removing one does.
    """

    id: UUID
    account_id: UUID
    type: TransactionType
    amount: MoneyOut
    balance_after: MoneyOut
    timestamp: datetime
    # No defaults: from_domain must pass them, and they are still null in JSON when unset.
    transfer_id: UUID | None  # set on both entries of a transfer
    title: str | None  # a transfer's title, or a closing payout's note

    @classmethod
    def from_domain(cls, transaction: Transaction) -> Self:
        """Build the response schema from a domain Transaction."""
        return cls(
            id=transaction.id,
            account_id=transaction.account_id,
            type=transaction.type,
            amount=MoneyOut.from_domain(transaction.amount),
            balance_after=MoneyOut.from_domain(transaction.balance_after),
            timestamp=transaction.timestamp,
            transfer_id=transaction.transfer_id,
            title=transaction.title,
        )
