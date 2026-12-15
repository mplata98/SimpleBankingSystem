"""Transaction: the immutable record of one balance change, and the clock it is stamped with."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final, override
from uuid import UUID, uuid4

from banking.money import Money

# A type alias (PEP 695). In Java this would be a Clock interface; in Python any function that
# takes no arguments and returns a datetime will do, so tests can pass a fixed-time function.
type Clock = Callable[[], datetime]
"""A function returning the current time; injected so tests can use a fixed time."""

MAX_TITLE_LENGTH: Final = 140
"""Maximum length of a transfer title, counted after stripping surrounding whitespace."""

CLOSING_PAYOUT_TITLE: Final = "Paid out externally"
"""The title of every CLOSING_PAYOUT: the money left the bank (there is no real integration)."""


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime (the default clock)."""
    return datetime.now(UTC)


def check_period_bounds(start: datetime | None, end: datetime | None) -> None:
    """Raise unless ``[start, end)`` is a valid period: each bound None or aware, in order.

    Every ledger checks its period through this one function (CR 16 moved it here from the
    in-memory ledger), so both storage backends reject the same bounds with the same messages.
    Checked up front, not left to the comparisons: with an empty ledger nothing would be
    compared, and a naive bound would be accepted silently.

    Raises:
        TypeError: If a bound is not a datetime (a plain ``date`` included).
        ValueError: If a bound is naive (no time zone), or start is after end.
    """
    _check_bound("start", start)
    _check_bound("end", end)
    if start is not None and end is not None and start > end:
        raise ValueError(f"start must not be after end, got {start} and {end}")


def _check_bound(name: str, bound: datetime | None) -> None:
    """Raise if a period bound is not None or a timezone-aware datetime."""
    if bound is None:
        return
    if not isinstance(bound, datetime):
        raise TypeError(f"{name} must be a datetime, not {type(bound).__name__}")
    # The datetime docs' definition of "aware": utcoffset() returns a value. Aware datetimes in
    # different zones compare as instants, so any zone works.
    if bound.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware, got {bound!r}")


class TransactionType(StrEnum):
    """What kind of balance change a transaction records."""

    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    TRANSFER_IN = "TRANSFER_IN"
    TRANSFER_OUT = "TRANSFER_OUT"
    CLOSING_PAYOUT = "CLOSING_PAYOUT"


_CREDIT_TYPES: Final = frozenset({TransactionType.DEPOSIT, TransactionType.TRANSFER_IN})
"""Types that add money to the balance; every other type takes money out."""


# frozen: immutable, with value equality and a hash. slots: fixed attribute set, less memory.
# kw_only: with 11 fields, several of the same type, every caller must name each argument
# (Python's built-in answer to the Java builder pattern).
@dataclass(frozen=True, slots=True, kw_only=True)
class Transaction:
    """An immutable record of one balance change on one account (a ledger entry).

    Raises (on construction):
        ValueError: If timestamp's tzinfo is not datetime.UTC (naive, another zone, or a
            zero-offset zone other than UTC, such as GMT or Europe/London in winter), or
            balance_after is not in the amount's currency.
    """

    account_id: UUID
    client_id: UUID
    client_name: str  # snapshot at this moment; kept after a rename
    type: TransactionType
    amount: Money  # always positive; the type gives the direction
    # No default on purpose: default_factory=datetime.now would hide the clock from tests.
    timestamp: datetime  # timezone-aware UTC, from the injected clock
    balance_after: Money
    performed_by: UUID  # the ID of the User who made the change (the logged-in user)
    id: UUID = field(default_factory=uuid4)
    transfer_id: UUID | None = None  # shared by a transfer's two entries
    title: str | None = None  # a transfer's title, or a closing payout's note

    def __post_init__(self) -> None:
        """Check the timestamp (it comes from injected code, the clock) and the currencies.

        Account always builds consistent entries; the currency check is for entries rebuilt
        from storage (CR 16), where a row is input like any other.
        """
        # `is UTC`, not "offset is zero": Europe/London has offset 0 only in winter.
        # A naive datetime has tzinfo None, so this rejects it too.
        if self.timestamp.tzinfo is not UTC:
            raise ValueError(
                f"Transaction timestamp must be timezone-aware UTC, got {self.timestamp!r}"
            )
        if self.balance_after.currency is not self.amount.currency:
            raise ValueError(
                f"Transaction balance_after must be in {self.amount.currency}, "
                "the amount's currency"
            )

    @property
    def is_credit(self) -> bool:
        """True if this entry adds money to the balance (DEPOSIT, TRANSFER_IN)."""
        return self.type in _CREDIT_TYPES

    @property
    def signed_amount(self) -> Money:
        """The amount as a balance change: positive for credits, negative for debits."""
        if self.is_credit:  # one source of truth for "which types add money"
            return self.amount
        # copy_negate() only flips the sign, so it is always exact; unary minus would round to
        # the context precision first, like abs() vs copy_abs() in Money.
        return Money(self.amount.amount.copy_negate(), self.amount.currency)

    # __repr__ is the dataclass-generated one: every field with its name, unambiguous.

    @override
    def __str__(self) -> str:
        """Return a statement-like line: time, type, amount, balance after, client name, title.

        Example: ``2026-01-15 09:30:00 UTC DEPOSIT 100.00 USD, balance 100.00 USD (Ann Smith)``.
        """
        # The literal "UTC" is truthful because __post_init__ guarantees the zone.
        text = (
            f"{self.timestamp:%Y-%m-%d %H:%M:%S} UTC {self.type} {self.amount}, "
            f"balance {self.balance_after} ({self.client_name})"
        )
        if self.title is not None:
            text += f": {self.title}"
        return text
