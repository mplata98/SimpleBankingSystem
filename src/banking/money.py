"""Money value object and the currencies the bank supports."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Final, Self, override

from banking.exceptions import CurrencyMismatchError, InvalidAmountError

DECIMAL_PLACES: Final = 2
"""All supported currencies use 2 decimal places (cents / grosze)."""

MAX_AMOUNT: Final = Decimal("999999999999999.99")
"""Largest absolute amount. Keeps every sum of two amounts exact in Decimal's 28-digit context."""


class Currency(StrEnum):
    """Currencies the bank holds accounts in."""

    # Explicit values: in a StrEnum, auto() would produce the lower-case name ("usd").
    USD = "USD"
    EUR = "EUR"
    PLN = "PLN"


@dataclass(frozen=True, slots=True)
class Money:
    """An immutable amount of money in one currency.

    The amount is stored exactly as given: it is validated, never rounded or normalised.

    Raises (on construction):
        TypeError: If amount is not a Decimal or currency is not a Currency.
        InvalidAmountError: If amount is not finite (NaN, Infinity), has more than
            2 decimal places, or its absolute value exceeds MAX_AMOUNT.
    """

    amount: Decimal
    currency: Currency

    def __post_init__(self) -> None:
        """Validate the fields right after the generated ``__init__`` has set them."""
        if not isinstance(self.amount, Decimal):
            raise TypeError(
                f"Money amount must be a Decimal, not {type(self.amount).__name__}; "
                "use Decimal('10.50') or Money.parse('10.50', currency)"
            )
        if not isinstance(self.currency, Currency):
            raise TypeError(
                f"Money currency must be a Currency, not {type(self.currency).__name__}"
            )
        # The exponent is the power of ten of the last digit: Decimal("10.50") has -2.
        # For NaN and Infinity it is a string ('n', 'N', 'F') instead of an int.
        exponent = self.amount.as_tuple().exponent
        if not isinstance(exponent, int):
            raise InvalidAmountError(self.amount, "must be a finite number")
        if exponent < -DECIMAL_PLACES:
            raise InvalidAmountError(self.amount, f"more than {DECIMAL_PLACES} decimal places")
        # The bound keeps every Money below 10^15, so the exact sum or difference of two has at
        # most 18 digits and never rounds in Decimal's default 28-digit context. copy_abs() is
        # exact; abs() would round to the context precision first.
        if self.amount.copy_abs() > MAX_AMOUNT:
            raise InvalidAmountError(self.amount, f"exceeds the maximum of {MAX_AMOUNT}")

    @classmethod
    def parse(cls, amount: str, currency: Currency) -> Self:
        """Build Money from text such as ``"10.50"``.

        Raises:
            TypeError: If amount is not a str (Decimal() would silently accept a float).
            InvalidAmountError: If the text is not a number, is not finite, has more than
                2 decimal places, or its absolute value exceeds MAX_AMOUNT.
        """
        # Type hints are not enforced at runtime, so guard untyped callers (JSON, REPL).
        if not isinstance(amount, str):
            raise TypeError(f"Money.parse expects text, not {type(amount).__name__}")
        try:
            decimal_amount = Decimal(amount)
        except InvalidOperation as err:
            raise InvalidAmountError(amount, "not a number") from err
        # The constructor runs the same validation (decimal places, NaN) as any other Money.
        return cls(decimal_amount, currency)

    # Operators return the NotImplemented constant (not raise NotImplementedError) for a
    # non-Money operand: Python then tries the other operand and finally raises TypeError.

    def __add__(self, other: "Money") -> "Money":
        """Return the sum of two amounts in the same currency.

        Raises:
            CurrencyMismatchError: If the currencies differ.
        """
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: "Money") -> "Money":
        """Return the difference of two amounts in the same currency (may be negative).

        Raises:
            CurrencyMismatchError: If the currencies differ.
        """
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return Money(self.amount - other.amount, self.currency)

    # Ordering raises across currencies (no exchange rate), but == does not: the generated
    # __eq__ simply returns False for 10 USD vs 10 EUR, so Money works in sets, dicts and `in`.

    def __lt__(self, other: "Money") -> bool:
        """Return True if this amount is smaller than ``other`` (same currency only).

        Raises:
            CurrencyMismatchError: If the currencies differ.
        """
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return self.amount < other.amount

    def __le__(self, other: "Money") -> bool:
        """Return True if this amount is smaller than or equal to ``other`` (same currency only).

        Raises:
            CurrencyMismatchError: If the currencies differ.
        """
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return self.amount <= other.amount

    def __gt__(self, other: "Money") -> bool:
        """Return True if this amount is larger than ``other`` (same currency only).

        Raises:
            CurrencyMismatchError: If the currencies differ.
        """
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return self.amount > other.amount

    def __ge__(self, other: "Money") -> bool:
        """Return True if this amount is larger than or equal to ``other`` (same currency only).

        Raises:
            CurrencyMismatchError: If the currencies differ.
        """
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return self.amount >= other.amount

    def _require_same_currency(self, other: "Money") -> None:
        if self.currency is not other.currency:
            raise CurrencyMismatchError(self.currency, other.currency)

    @override
    def __repr__(self) -> str:
        """Return a constructor-like form, e.g. ``Money(Decimal('10.50'), Currency.USD)``."""
        return f"Money({self.amount!r}, Currency.{self.currency.name})"

    @override
    def __str__(self) -> str:
        """Return a readable form with 2 decimals and the currency code, e.g. ``10.50 USD``."""
        # .2f only pads here (10.5 -> 10.50); construction guarantees it never has to round.
        return f"{self.amount:.2f} {self.currency}"


def require_positive(money: Money) -> None:
    """Check that an operation amount (deposit, withdrawal, transfer) is greater than zero.

    Money itself may be zero or negative (balances, differences); this guard is for operations.

    Raises:
        InvalidAmountError: If the amount is zero or negative.
    """
    if money.amount <= 0:
        raise InvalidAmountError(str(money), "must be positive")
