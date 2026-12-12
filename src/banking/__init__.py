"""Simple Banking System.

Public classes (Client, Bank, Transaction, ...) will be re-exported here
once they are implemented, so users can write ``from banking import Bank``.
"""

from importlib.metadata import version

# Single source of truth for the version is pyproject.toml (bumped by release-please);
# read it from the installed package metadata instead of repeating it here.
__version__ = version("simple-banking-system")
