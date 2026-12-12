"""Custom exceptions raised by the banking package.

Every error derives from ``BankingError``, so callers can catch all banking errors at once.
"""

from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # type-only import: money.py imports this module at runtime
    from banking.money import Currency


class BankingError(Exception):
    """Base class for every error raised by the banking package."""


class InvalidAmountError(BankingError):
    """An amount is not acceptable: unparseable, not finite, >2 decimals, or not positive."""

    def __init__(self, amount: Decimal | str, reason: str) -> None:
        super().__init__(f"Invalid amount {amount!s}: {reason}")
        self.amount = amount
        self.reason = reason


class CurrencyMismatchError(BankingError):
    """Two amounts in different currencies were combined or compared."""

    def __init__(self, left: "Currency", right: "Currency") -> None:
        super().__init__(f"Currency mismatch: cannot combine {left} with {right}")
        self.left = left
        self.right = right


class InvalidClientNameError(BankingError):
    """A client name is not acceptable: empty after stripping, or too long."""

    def __init__(self, reason: str) -> None:
        # The rejected name is left out on purpose: names are personal data, and error
        # messages end up in logs.
        super().__init__(f"Invalid client name: {reason}")
        self.reason = reason
