"""InMemoryUserRepository: user logins kept in dicts, seen through one unit of work."""

import copy
from collections import ChainMap
from typing import Final, override
from uuid import UUID

from banking.exceptions import UsernameTakenError, UserNotFoundError
from banking.user import User


class InMemoryUserRepository:
    """UserRepository over committed data plus this unit of work's staged changes.

    Like InMemoryClientRepository, it stores and hands out deep copies. Usernames are unique:
    the check scans every user, which is O(n) and fine in memory (a database would use a unique
    index). Bank holds a lock around every user creation, so two units of work can't both pass
    the check for the same name.
    """

    def __init__(self, *, committed: dict[UUID, User], staged: dict[UUID, User]) -> None:
        # ChainMap: lookups try `staged` first, then `committed`; writes go to `staged` only.
        self._view: Final = ChainMap(staged, committed)

    async def add(self, user: User) -> None:
        """Stage a new user.

        Raises:
            TypeError: If user is not a User.
            ValueError: If a user with this ID is already stored.
            UsernameTakenError: If another user already has this username.
        """
        if not isinstance(user, User):
            raise TypeError(f"user must be a User, not {type(user).__name__}")
        if user.id in self._view:
            raise ValueError(f"User {user.id} already exists")
        # User stores usernames in lower case, so == compares them case-insensitively.
        if any(stored.username == user.username for stored in self._view.values()):
            raise UsernameTakenError()
        self._view[user.id] = copy.deepcopy(user)

    async def get(self, user_id: UUID) -> User:
        """Return a copy of the user.

        Raises:
            UserNotFoundError: If no user has this ID.
        """
        try:
            user = self._view[user_id]
        except KeyError:
            raise UserNotFoundError(user_id) from None
        return copy.deepcopy(user)

    async def get_by_username(self, username: str) -> User:
        """Return a copy of the user with exactly this (lower-case) username.

        Raises:
            UserNotFoundError: If no user has this username.
        """
        # next() with a default: the first match, or None when the generator runs out.
        found = next((user for user in self._view.values() if user.username == username), None)
        if found is None:
            raise UserNotFoundError()  # the username stays out of the message
        return copy.deepcopy(found)

    async def update(self, user: User) -> None:
        """Stage the user's new state (replaces the stored one).

        Raises:
            TypeError: If user is not a User.
            UserNotFoundError: If no user has this ID.
        """
        if not isinstance(user, User):
            raise TypeError(f"user must be a User, not {type(user).__name__}")
        if user.id not in self._view:
            raise UserNotFoundError(user.id)
        # No username check: username is Final, so an update can't change it.
        self._view[user.id] = copy.deepcopy(user)

    async def get_by_client(self, client_id: UUID) -> User | None:
        """Return a copy of the client's customer login, or None if the client has none."""
        # O(n), like get_by_username: fine in memory (a database would index client_id).
        found = next((user for user in self._view.values() if user.client_id == client_id), None)
        return None if found is None else copy.deepcopy(found)

    @override
    def __repr__(self) -> str:
        # Counts, never contents: usernames are personal data, and reprs end up in logs.
        staged = len(self._view.maps[0])
        return f"InMemoryUserRepository(users={len(self._view)}, staged={staged})"
