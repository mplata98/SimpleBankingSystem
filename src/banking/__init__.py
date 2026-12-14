"""Simple Banking System.

The public classes and functions are re-exported here, so users can write
``from banking import Client, Money, Currency`` instead of importing from each module.
"""

from importlib.metadata import version

from banking.account import Account, AccountStatus
from banking.audit import AuditAction, AuditEntry, AuditLogPage
from banking.bank import Bank
from banking.client import Client, ClientStatus
from banking.exceptions import (
    AccountClosedError,
    AccountNotEmptyError,
    AccountNotFoundError,
    AuthenticationError,
    BankingError,
    ClientAnonymisedError,
    ClientClosedError,
    ClientNotClosedError,
    ClientNotFoundError,
    CurrencyMismatchError,
    IdempotencyKeyInUseError,
    IdempotencyKeyReusedError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidClientNameError,
    InvalidTransferTitleError,
    InvalidUsernameError,
    PermissionDeniedError,
    SameAccountTransferError,
    TransactionNotFoundError,
    UsernameTakenError,
    UserNotFoundError,
)
from banking.money import Currency, Money, require_positive
from banking.report import BalancesReport, ClientBalances
from banking.statement import Statement
from banking.transaction import Transaction, TransactionType
from banking.user import PasswordHash, Role, User

# Single source of truth for the version is pyproject.toml (bumped by release-please);
# read it from the installed package metadata instead of repeating it here.
__version__ = version("simple-banking-system")

# The names that make up the package's public API (also what `from banking import *` imports).
__all__ = [
    "Account",
    "AccountClosedError",
    "AccountNotEmptyError",
    "AccountNotFoundError",
    "AccountStatus",
    "AuditAction",
    "AuditEntry",
    "AuditLogPage",
    "AuthenticationError",
    "BalancesReport",
    "Bank",
    "BankingError",
    "Client",
    "ClientAnonymisedError",
    "ClientBalances",
    "ClientClosedError",
    "ClientNotClosedError",
    "ClientNotFoundError",
    "ClientStatus",
    "Currency",
    "CurrencyMismatchError",
    "IdempotencyKeyInUseError",
    "IdempotencyKeyReusedError",
    "InsufficientFundsError",
    "InvalidAmountError",
    "InvalidClientNameError",
    "InvalidTransferTitleError",
    "InvalidUsernameError",
    "Money",
    "PasswordHash",
    "PermissionDeniedError",
    "Role",
    "SameAccountTransferError",
    "Statement",
    "Transaction",
    "TransactionNotFoundError",
    "TransactionType",
    "User",
    "UserNotFoundError",
    "UsernameTakenError",
    "__version__",
    "require_positive",
]
