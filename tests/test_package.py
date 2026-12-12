"""Smoke tests: the package is installed, importable and exposes its public names."""

from importlib.metadata import version

import banking
from banking import (
    BankingError,
    Client,
    ClientStatus,
    Currency,
    CurrencyMismatchError,
    InvalidAmountError,
    InvalidClientNameError,
    Money,
    require_positive,
)


def test_package_version_matches_installed_metadata() -> None:
    assert banking.__version__ == version("simple-banking-system")


def test_public_names_are_importable_from_package() -> None:
    # The `from banking import ...` at the top proves the names are importable;
    # __all__ declares exactly which names form the package's public API.
    assert set(banking.__all__) == {
        "__version__",
        BankingError.__name__,
        Client.__name__,
        ClientStatus.__name__,
        Currency.__name__,
        CurrencyMismatchError.__name__,
        InvalidAmountError.__name__,
        InvalidClientNameError.__name__,
        Money.__name__,
        require_positive.__name__,
    }
