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


class AccountNotEmptyError(BankingError):
    """An account that still holds money was to be closed (409)."""

    def __init__(self, account_id: UUID, balance: "Money") -> None:
        super().__init__(
            f"Account {account_id} still holds {balance}; only an empty account can be closed"
        )
        self.account_id = account_id
        self.balance = balance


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


class ClientClosedError(BankingError):
    """The client is closed: it can't be closed again, renamed, or get a new account (409)."""

    def __init__(self, client_id: UUID) -> None:
        super().__init__(f"Client {client_id} is closed")
        self.client_id = client_id


# Hard close (CR 15). The messages hold the ID only: the name is what is being erased.


class ClientNotClosedError(BankingError):
    """Only a closed client can be anonymised; this one is still active (409)."""

    def __init__(self, client_id: UUID) -> None:
        super().__init__(f"Client {client_id} is not closed; close it before anonymising")
        self.client_id = client_id


class ClientAnonymisedError(BankingError):
    """The client is already anonymised; anonymising is irreversible and done once (409)."""

    def __init__(self, client_id: UUID) -> None:
        super().__init__(f"Client {client_id} is already anonymised")
        self.client_id = client_id


# Users and logins (CR 11). No message holds a username: usernames are personal data too.


class InvalidUsernameError(BankingError):
    """A username breaks the rules: 3 to 32 ASCII letters, digits, '.', '_' or '-'."""

    def __init__(self, reason: str) -> None:
        # The rejected username is left out on purpose, like the client name.
        super().__init__(f"Invalid username: {reason}")
        self.reason = reason


class UsernameTakenError(BankingError):
    """Another user already has this username (compared case-insensitively)."""

    def __init__(self) -> None:
        super().__init__("Username is already taken")


class UserNotFoundError(BankingError):
    """No user with the given ID (or, for a lookup by username, that username) is stored."""

    def __init__(self, user_id: UUID | None = None) -> None:
        # None for a lookup by username, which is left out of the message.
        super().__init__("User not found" if user_id is None else f"User {user_id} not found")
        self.user_id = user_id


class AuthenticationError(BankingError):
    """Who the caller is could not be established: no, bad or expired token, or failed login.

    Raised only by the API layer, but defined here so the one BankingError handler maps it.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


# Not named PermissionError: that builtin is an OSError for file permissions, and shadowing it
# would be a trap for every module that imports this one.
class PermissionDeniedError(BankingError):
    """The caller is authenticated but lacks the role the action needs."""

    def __init__(self) -> None:
        super().__init__("This action requires the ADMIN role")


# Idempotency keys (CR 12). No message holds the key: it is client input, and echoing client
# input back in a response is avoided (the key is still shown in reprs, for debugging).


class IdempotencyKeyReusedError(BankingError):
    """An idempotency key was sent again with a different request (422)."""

    def __init__(self) -> None:
        super().__init__("This idempotency key was already used for a different request")


class IdempotencyKeyInUseError(BankingError):
    """A request with this idempotency key is still being processed (409)."""

    def __init__(self) -> None:
        super().__init__("A request with this idempotency key is still in progress; retry later")


class TransactionNotFoundError(BankingError):
    """No ledger entry with the given ID is stored (404)."""

    def __init__(self, transaction_id: UUID) -> None:
        super().__init__(f"Transaction {transaction_id} not found")
        self.transaction_id = transaction_id
