"""Smoke tests: the package is installed, importable and exposes its public names."""

from importlib.metadata import version

import banking
from banking import (
    Account,
    AccountClosedError,
    AccountNotFoundError,
    AccountStatus,
    AuditAction,
    AuditEntry,
    AuditLogPage,
    AuthenticationError,
    BalancesReport,
    Bank,
    BankingError,
    Client,
    ClientBalances,
    ClientNotFoundError,
    ClientStatus,
    Currency,
    CurrencyMismatchError,
    IdempotencyKeyInUseError,
    IdempotencyKeyReusedError,
    InsufficientFundsError,
    InvalidAmountError,
    InvalidClientNameError,
    InvalidTransferTitleError,
    InvalidUsernameError,
    Money,
    PasswordHash,
    PermissionDeniedError,
    Role,
    SameAccountTransferError,
    Statement,
    Transaction,
    TransactionNotFoundError,
    TransactionType,
    User,
    UsernameTakenError,
    UserNotFoundError,
    require_positive,
)


def test_package_version_matches_installed_metadata() -> None:
    assert banking.__version__ == version("simple-banking-system")


def test_public_names_are_importable_from_package() -> None:
    # The `from banking import ...` at the top proves the names are importable;
    # __all__ declares exactly which names form the package's public API.
    assert set(banking.__all__) == {
        "__version__",
        Account.__name__,
        AccountClosedError.__name__,
        AccountNotFoundError.__name__,
        AccountStatus.__name__,
        AuditAction.__name__,
        AuditEntry.__name__,
        AuditLogPage.__name__,
        AuthenticationError.__name__,
        BalancesReport.__name__,
        Bank.__name__,
        BankingError.__name__,
        Client.__name__,
        ClientBalances.__name__,
        ClientNotFoundError.__name__,
        ClientStatus.__name__,
        Currency.__name__,
        CurrencyMismatchError.__name__,
        IdempotencyKeyInUseError.__name__,
        IdempotencyKeyReusedError.__name__,
        InsufficientFundsError.__name__,
        InvalidAmountError.__name__,
        InvalidClientNameError.__name__,
        InvalidTransferTitleError.__name__,
        InvalidUsernameError.__name__,
        Money.__name__,
        PasswordHash.__name__,
        PermissionDeniedError.__name__,
        Role.__name__,
        SameAccountTransferError.__name__,
        Statement.__name__,
        Transaction.__name__,
        TransactionNotFoundError.__name__,
        TransactionType.__name__,
        User.__name__,
        UsernameTakenError.__name__,
        UserNotFoundError.__name__,
        require_positive.__name__,
    }
