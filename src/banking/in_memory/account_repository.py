"""InMemoryAccountRepository: accounts kept in dicts, seen through one unit of work."""

import copy
from collections import ChainMap
from typing import Final, override
from uuid import UUID

from banking.account import Account
from banking.exceptions import AccountNotFoundError


class InMemoryAccountRepository:
    """AccountRepository over committed data plus this unit of work's staged changes.

    It stores and hands out deep copies, so a caller's object and the stored one never share
    state: a deposit on a loaded account changes nothing until ``update()`` is called and the
    unit of work commits.
    """

    def __init__(self, *, committed: dict[UUID, Account], staged: dict[UUID, Account]) -> None:
        # ChainMap: lookups try `staged` first, then `committed`; writes go to `staged` only.
        self._view: Final = ChainMap(staged, committed)

    async def add(self, account: Account) -> None:
        """Stage a new account.

        Raises:
            TypeError: If account is not an Account.
            ValueError: If an account with this ID is already stored.
        """
        _require_account(account)
        if account.id in self._view:
            raise ValueError(f"Account {account.id} already exists")
        self._view[account.id] = copy.deepcopy(account)

    async def get(self, account_id: UUID) -> Account:
        """Return a copy of the account.

        Raises:
            AccountNotFoundError: If no account has this ID.
        """
        try:
            account = self._view[account_id]
        except KeyError:
            raise AccountNotFoundError(account_id) from None
        return copy.deepcopy(account)

    async def update(self, account: Account) -> None:
        """Stage the account's new state (replaces the stored one).

        Raises:
            TypeError: If account is not an Account.
            AccountNotFoundError: If no account has this ID.
        """
        _require_account(account)
        if account.id not in self._view:
            raise AccountNotFoundError(account.id)
        self._view[account.id] = copy.deepcopy(account)

    async def list_by_client(self, client_id: UUID) -> list[Account]:
        """Return copies of the client's accounts, in the order they were added.

        An unknown client, or one without accounts, gives an empty list: checking that the
        client exists is the caller's job (Bank, CR 05).
        """
        return [
            copy.deepcopy(account)
            for account in self._view.values()
            if account.client_id == client_id
        ]

    @override
    def __repr__(self) -> str:
        # Counts, never contents, like the other storage reprs.
        staged = len(self._view.maps[0])  # maps[0] is the writable layer: the staged dict
        return f"InMemoryAccountRepository(accounts={len(self._view)}, staged={staged})"


def _require_account(account: Account) -> None:
    """Raise TypeError if ``account`` is not an Account (guards untyped callers)."""
    if not isinstance(account, Account):
        raise TypeError(f"account must be an Account, not {type(account).__name__}")
