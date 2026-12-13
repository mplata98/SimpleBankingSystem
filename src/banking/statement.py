"""Statement: one account's transactions over a period, with its totals (a read model)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import override

from banking.account import Account
from banking.money import Money
from banking.transaction import Transaction


# Like a Java record: frozen (immutable, generated __eq__ / __hash__), slotted, and kw_only, so
# the defaulted start / end can sit before the required fields and every caller names them.
@dataclass(frozen=True, slots=True, kw_only=True)
class Statement:
    """One account's transactions in the period ``[start, end)``, oldest first.

    A read model: built by ``Bank.statement()``, never stored. The totals and the closing
    balance are computed from the fields, so they always agree with the transactions.
    ``account`` is a snapshot taken when the statement was built: ``account.balance`` is the
    balance then, while ``closing_balance`` is the balance at the end of the period.

    Raises (on construction):
        ValueError: If a bound is not a UTC datetime, opening_balance is not in the account's
            currency, or a transaction belongs to another account.
    """

    account: Account
    start: datetime | None = None  # None: from the first transaction
    end: datetime | None = None  # None: up to the latest transaction; excluded if given
    opening_balance: Money
    transactions: tuple[Transaction, ...]  # a tuple, not a list: frozen only goes one level deep

    def __post_init__(self) -> None:
        """Check what keeps the statement truthful; ValueError, as only Bank builds one."""
        # `is UTC`, like Transaction: the "UTC" that __str__ prints must be true.
        for name, bound in (("start", self.start), ("end", self.end)):
            if bound is not None and bound.tzinfo is not UTC:
                raise ValueError(f"Statement {name} must be UTC, got {bound!r}")
        if self.opening_balance.currency is not self.account.currency:
            raise ValueError(
                f"Statement opening_balance must be in {self.account.currency}, "
                f"got {self.opening_balance.currency}"
            )
        # This check is what makes "no combined statement" structural: one account, so one
        # currency, and never the other side of a transfer.
        for transaction in self.transactions:
            if transaction.account_id != self.account.id:
                raise ValueError(
                    f"Statement of account {self.account.id} got transaction {transaction.id} "
                    f"of account {transaction.account_id}"
                )

    @property
    def total_in(self) -> Money:
        """The sum of the credits (deposits and incoming transfers) in the period."""
        # sum() starts from 0 (an int) by default, and 0 + Money is not defined: pass a start.
        return sum((t.amount for t in self.transactions if t.is_credit), start=self._zero())

    @property
    def total_out(self) -> Money:
        """The sum of the debits (withdrawals, outgoing transfers, payouts) in the period."""
        return sum((t.amount for t in self.transactions if not t.is_credit), start=self._zero())

    @property
    def closing_balance(self) -> Money:
        """The balance at the end of the period."""
        # Summed from signed_amount, not opening + in - out, so the invariant test compares two
        # calculations and catches totals that disagree with signed_amount.
        return sum((t.signed_amount for t in self.transactions), start=self.opening_balance)

    # __repr__ is the dataclass-generated one: every field, unambiguous.

    @override
    def __str__(self) -> str:
        """Return a readable text statement: header, one line per transaction, totals."""
        # An empty list is falsy, so `or` supplies the fallback line without an if.
        lines = [str(t) for t in self.transactions] or ["No transactions in this period"]
        return "\n".join(
            [
                f"Statement for {self.account.currency} account {self.account.id}",
                f"Period: {_period_text(self.start, self.end)}",
                f"Opening balance: {self.opening_balance}",
                *lines,
                f"Total in: {self.total_in}",
                f"Total out: {self.total_out}",
                f"Closing balance: {self.closing_balance}",
            ]
        )

    def _zero(self) -> Money:
        return Money(Decimal("0"), self.account.currency)


def _utc_text(moment: datetime) -> str:
    """Format a UTC moment the way Transaction does: ``2026-01-15 09:30:00 UTC``."""
    return f"{moment:%Y-%m-%d %H:%M:%S} UTC"


def _period_text(start: datetime | None, end: datetime | None) -> str:
    """Describe ``[start, end)`` in words; "before" says honestly that end is excluded."""
    parts: list[str] = []
    if start is not None:
        parts.append(f"from {_utc_text(start)}")
    if end is not None:
        parts.append(f"before {_utc_text(end)}")
    return ", ".join(parts) or "all history"  # an empty join is "", which is falsy
