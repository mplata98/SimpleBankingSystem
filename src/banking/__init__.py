"""Simple Banking System.

The public classes and functions are re-exported here, so users can write
``from banking import Client, Money, Currency`` instead of importing from each module.
"""

from importlib.metadata import version

from banking.client import Client, ClientStatus
from banking.exceptions import (
    BankingError,
    CurrencyMismatchError,
    InvalidAmountError,
    InvalidClientNameError,
)
from banking.money import Currency, Money, require_positive

# Single source of truth for the version is pyproject.toml (bumped by release-please);
# read it from the installed package metadata instead of repeating it here.
__version__ = version("simple-banking-system")

# The names that make up the package's public API (also what `from banking import *` imports).
__all__ = [
    "BankingError",
    "Client",
    "ClientStatus",
    "Currency",
    "CurrencyMismatchError",
    "InvalidAmountError",
    "InvalidClientNameError",
    "Money",
    "__version__",
    "require_positive",
]
