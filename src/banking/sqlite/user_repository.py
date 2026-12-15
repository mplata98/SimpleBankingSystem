"""SqliteUserRepository: user logins in the ``users`` table, seen through one session."""

from typing import Final, override
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from banking.exceptions import UsernameTakenError, UserNotFoundError
from banking.sqlite.models import UserRow
from banking.user import PasswordHash, User


class SqliteUserRepository:
    """UserRepository over one AsyncSession (one unit of work's transaction).

    Usernames are unique: add() checks with a query, and the unique index on ``username`` is
    the real guard (it holds even for another process). Callers get new User objects.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session: Final = session
        # The rows this transaction has read or added, by ID. The session's identity map holds
        # rows only weakly: once get() has turned a row into a User, nothing refers to the row,
        # so Python frees it, and update()'s select would load it afresh with the *current*
        # version. The optimistic check would then compare a version with itself. Holding the
        # rows here keeps the version that was read, for as long as the unit of work lasts.
        self._rows: Final[dict[UUID, UserRow]] = {}
        # The IDs deleted in this unit of work. Their rows are gone, so add() could not tell
        # such an ID from a new one; an ID is never reused (the in-memory tombstone rule).
        self._deleted: Final[set[UUID]] = set()

    async def add(self, user: User) -> None:
        """Stage a new user.

        Raises:
            TypeError: If user is not a User.
            ValueError: If a user with this ID is already stored.
            UsernameTakenError: If another user already has this username.
        """
        if not isinstance(user, User):
            raise TypeError(f"user must be a User, not {type(user).__name__}")
        if user.id in self._deleted or await self._row(user.id) is not None:
            raise ValueError(f"User {user.id} already exists")
        # User stores usernames in lower case, so an exact match is case-insensitive.
        if await self._row_by_username(user.username) is not None:
            raise UsernameTakenError()
        row = UserRow(
            id=user.id,
            username=user.username,
            password_hash=user.password_hash,
            role=user.role,
            client_id=user.client_id,
            is_active=user.is_active,
        )
        self._session.add(row)
        self._rows[row.id] = row

    async def get(self, user_id: UUID) -> User:
        """Return a copy of the user.

        Raises:
            UserNotFoundError: If no user has this ID.
        """
        row = await self._row(user_id)
        if row is None:
            raise UserNotFoundError(user_id)
        return _to_user(row)

    async def get_by_username(self, username: str) -> User:
        """Return a copy of the user with exactly this (lower-case) username.

        Raises:
            UserNotFoundError: If no user has this username.
        """
        row = await self._row_by_username(username)
        if row is None:
            raise UserNotFoundError()  # the username stays out of the message
        return _to_user(row)

    async def update(self, user: User) -> None:
        """Stage the user's new state (replaces the stored one).

        Unlike the in-memory upsert, a user deleted meanwhile is not brought back: its row is
        gone, so this raises UserNotFoundError.

        Raises:
            TypeError: If user is not a User.
            UserNotFoundError: If no user has this ID.
        """
        if not isinstance(user, User):
            raise TypeError(f"user must be a User, not {type(user).__name__}")
        row = await self._row(user.id)
        if row is None:
            raise UserNotFoundError(user.id)
        # Every other field is Final on User, so is_active is the only one that can change.
        row.is_active = user.is_active

    async def get_by_client(self, client_id: UUID) -> User | None:
        """Return a copy of the client's customer login, or None if the client has none."""
        row = await self._session.scalar(select(UserRow).where(UserRow.client_id == client_id))
        return None if row is None else _to_user(self._keep(row))

    async def delete(self, user_id: UUID) -> None:
        """Stage the user's removal: no lookup in this unit of work finds it any more.

        Raises:
            TypeError: If user_id is not a UUID.
            UserNotFoundError: If no user has this ID (or it was deleted in this block).
        """
        if not isinstance(user_id, UUID):
            raise TypeError(f"user_id must be a UUID, not {type(user_id).__name__}")
        row = await self._row(user_id)
        if row is None:
            raise UserNotFoundError(user_id)
        await self._session.delete(row)
        # Flush now: inside one flush SQLAlchemy emits INSERTs and UPDATEs before DELETEs, so a
        # later add() of the same username would otherwise hit the unique index before this
        # row is gone. (Hibernate's "inserts before deletes" flush order, here in Python.)
        await self._session.flush()
        self._deleted.add(user_id)
        del self._rows[user_id]

    async def _row(self, user_id: UUID) -> UserRow | None:
        """The user's row, or None (a select, so this session's changes are flushed first)."""
        row = await self._session.scalar(select(UserRow).where(UserRow.id == user_id))
        return None if row is None else self._keep(row)

    async def _row_by_username(self, username: str) -> UserRow | None:
        """The row with exactly this username, or None."""
        row = await self._session.scalar(select(UserRow).where(UserRow.username == username))
        return None if row is None else self._keep(row)

    def _keep(self, row: UserRow) -> UserRow:
        """Hold on to a row read in this transaction (see __init__), and return it."""
        self._rows[row.id] = row
        return row

    @override
    def __repr__(self) -> str:
        # Nothing from the rows: usernames are personal data, and reprs end up in logs.
        return f"SqliteUserRepository(deleted={len(self._deleted)})"


def _to_user(row: UserRow) -> User:
    """A new User from its row: every read hands out its own copy."""
    return User.restore(
        id=row.id,
        username=row.username,
        # The column is a plain str; the row holds what hash_password made when it was stored.
        password_hash=PasswordHash(row.password_hash),
        role=row.role,
        client_id=row.client_id,
        is_active=row.is_active,
    )
