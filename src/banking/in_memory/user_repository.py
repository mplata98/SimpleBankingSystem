"""InMemoryUserRepository: user logins kept in dicts, seen through one unit of work."""

import copy
from collections import ChainMap
from collections.abc import Iterator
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

    A deleted user (CR 15) stays in the committed map until commit, so every read must go
    through ``_exists`` or ``_live_users``, which skip this unit of work's tombstones.
    """

    def __init__(
        self, *, committed: dict[UUID, User], staged: dict[UUID, User], deleted: set[UUID]
    ) -> None:
        # ChainMap: lookups try `staged` first, then `committed`; writes go to `staged` only.
        self._view: Final = ChainMap(staged, committed)
        # The IDs this unit of work deletes (tombstones). A ChainMap can't delete a committed
        # entry (del reaches only the staged map), so every read skips these instead, and
        # InMemoryStorage.apply() removes them from the committed users on commit.
        self._deleted: Final = deleted

    def _exists(self, user_id: UUID) -> bool:
        """Whether a user with this ID is visible here: stored, and not deleted in this block."""
        return user_id in self._view and user_id not in self._deleted

    def _live_users(self) -> Iterator[User]:
        """The users visible here: committed and staged, minus this block's deletes."""
        return (user for user_id, user in self._view.items() if user_id not in self._deleted)

    async def add(self, user: User) -> None:
        """Stage a new user.

        Raises:
            TypeError: If user is not a User.
            ValueError: If a user with this ID is already stored.
            UsernameTakenError: If another user already has this username.
        """
        if not isinstance(user, User):
            raise TypeError(f"user must be a User, not {type(user).__name__}")
        # An ID is never reused, not even one deleted in this block: a tombstoned ID would be
        # staged, hidden by every read, and dropped by apply() without a word.
        if user.id in self._view or user.id in self._deleted:
            raise ValueError(f"User {user.id} already exists")
        # User stores usernames in lower case, so == compares them case-insensitively. A user
        # deleted in this block no longer holds its username (read-your-writes).
        if any(stored.username == user.username for stored in self._live_users()):
            raise UsernameTakenError()
        self._view[user.id] = copy.deepcopy(user)

    async def get(self, user_id: UUID) -> User:
        """Return a copy of the user.

        Raises:
            UserNotFoundError: If no user has this ID.
        """
        if not self._exists(user_id):
            raise UserNotFoundError(user_id)
        return copy.deepcopy(self._view[user_id])

    async def get_by_username(self, username: str) -> User:
        """Return a copy of the user with exactly this (lower-case) username.

        Raises:
            UserNotFoundError: If no user has this username.
        """
        # next() with a default: the first match, or None when the generator runs out.
        found = next((user for user in self._live_users() if user.username == username), None)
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
        if not self._exists(user.id):
            raise UserNotFoundError(user.id)
        # No username check: username is Final, so an update can't change it.
        self._view[user.id] = copy.deepcopy(user)

    async def get_by_client(self, client_id: UUID) -> User | None:
        """Return a copy of the client's customer login, or None if the client has none."""
        # O(n), like get_by_username: fine in memory (a database would index client_id).
        found = next((user for user in self._live_users() if user.client_id == client_id), None)
        return None if found is None else copy.deepcopy(found)

    async def delete(self, user_id: UUID) -> None:
        """Stage the user's removal: no lookup in this unit of work finds it any more.

        Raises:
            TypeError: If user_id is not a UUID.
            UserNotFoundError: If no user has this ID (or it was deleted in this block).
        """
        if not isinstance(user_id, UUID):
            raise TypeError(f"user_id must be a UUID, not {type(user_id).__name__}")
        if not self._exists(user_id):
            raise UserNotFoundError(user_id)
        self._view.pop(user_id, None)  # ChainMap.pop touches only the staged map
        self._deleted.add(user_id)

    @override
    def __repr__(self) -> str:
        # Counts, never contents: usernames are personal data, and reprs end up in logs.
        live = sum(1 for _ in self._live_users())
        staged = len(self._view.maps[0])
        return (
            f"InMemoryUserRepository(users={live}, staged={staged}, deleted={len(self._deleted)})"
        )
