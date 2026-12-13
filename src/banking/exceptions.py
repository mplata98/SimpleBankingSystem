"""Custom exceptions raised by the banking package.

Every error derives from ``BankingError``, so callers can catch all banking errors at once.
"""

from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:  # type-only import: money.py imports this module at runtime
    from banking.money import Currency, Money


class BankingError(Exception):
    """Base class for every error raised by the banking package."""


class InvalidAmountError(BankingError):
    """An amount is not acceptable.

    Unparseable, not finite, more than 2 decimals, not positive, or above the maximum.
    """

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


class InsufficientFundsError(BankingError):
    """A debit (a withdrawal or a transfer) is larger than the account balance."""

    # Keyword-only (the bare *): both arguments are Money, so swapping them positionally would
    # type-check and silently produce a wrong message.
    def __init__(self, *, balance: "Money", requested: "Money") -> None:
        # The wording names no operation: withdrawals and transfers raise the same error.
        super().__init__(f"Insufficient funds: requested {requested}, balance is {balance}")
        self.balance = balance
        self.requested = requested


class AccountClosedError(BankingError):
    """An operation was attempted on a closed account."""

    def __init__(self, account_id: UUID) -> None:
        super().__init__(f"Account {account_id} is closed")
        self.account_id = account_id


class SameAccountTransferError(BankingError):
    """A transfer named the same account as sender and receiver."""

    def __init__(self, account_id: UUID) -> None:
        super().__init__(f"Cannot transfer from account {account_id} to itself")
        self.account_id = account_id


class InvalidTransferTitleError(BankingError):
    """A transfer title is not acceptable: empty after stripping, or too long."""

    def __init__(self, reason: str) -> None:
        # The title is left out on purpose: it is free text and may hold personal data.
        super().__init__(f"Invalid transfer title: {reason}")
        self.reason = reason


# The not-found messages hold the ID only: no names (personal data), and from CR 10 the API
# answers "not yours" with the same 404, so the message never says whose the record is.


class ClientNotFoundError(BankingError):
    """No client with the given ID is stored."""

    def __init__(self, client_id: UUID) -> None:
        super().__init__(f"Client {client_id} not found")
        self.client_id = client_id


class AccountNotFoundError(BankingError):
    """No account with the given ID is stored."""

    def __init__(self, account_id: UUID) -> None:
        super().__init__(f"Account {account_id} not found")
        self.account_id = account_id
