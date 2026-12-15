"""User: a login (username, password hash, role), and the roles a user can have."""

import re
from enum import StrEnum
from typing import Final, NewType, Self, override
from uuid import UUID, uuid4

from banking.account import Account
from banking.exceptions import InvalidUsernameError

PasswordHash = NewType("PasswordHash", str)
"""An Argon2 password hash. Only banking.api.security makes one from a password.

NewType costs nothing at runtime (``PasswordHash("x")`` is the str ``"x"``), but to mypy a plain
str, such as a password, is not a PasswordHash: passing one where a hash is expected is an error.
"""

MIN_USERNAME_LENGTH: Final = 3
MAX_USERNAME_LENGTH: Final = 32

# rf-string: {{ and }} are literal braces of the {m,n} quantifier; {MIN_USERNAME_LENGTH - 1}
# is interpolated. The first character is counted separately, hence the "- 1".
USERNAME_PATTERN: Final = re.compile(
    rf"[A-Za-z0-9][A-Za-z0-9._-]{{{MIN_USERNAME_LENGTH - 1},{MAX_USERNAME_LENGTH - 1}}}"
)
"""The username rule, stated once: creation and lookup both use it, with fullmatch."""

_USERNAME_RULE: Final = (
    f"must be {MIN_USERNAME_LENGTH} to {MAX_USERNAME_LENGTH} characters: ASCII letters, "
    "digits, '.', '_' or '-', starting with a letter or digit"
)


class Role(StrEnum):
    """What a user may do: an admin manages the bank, a customer uses their own accounts."""

    ADMIN = "ADMIN"
    CUSTOMER = "CUSTOMER"


class User:
    """A login: username, password hash and role. A customer is linked to one Client.

    The plain password never reaches this class: the API hashes it first. Usernames are stored
    in lower case, so "Ann.Smith" and "ann.smith" are the same login.

    ``id`` is None for a new user (a fresh UUID is drawn); storage passes the stored one.

    Raises (on construction):
        TypeError: If username or password_hash is not a str, role is not a Role, or client_id
            or id is neither a UUID nor None.
        ValueError: If password_hash is empty, a customer has no client_id, or an admin has one.
        InvalidUsernameError: If username breaks the username rules.
    """

    __slots__ = ("_is_active", "client_id", "id", "password_hash", "role", "username")

    # Keyword-only (the bare *): username and password_hash are both str at runtime, so
    # swapping them positionally would type-check and silently store the password as the name.
    def __init__(
        self,
        *,
        username: str,
        password_hash: PasswordHash,
        role: Role,
        client_id: UUID | None = None,
        id: UUID | None = None,
    ) -> None:
        self.username: Final = normalize_username(username)
        self.password_hash: Final = _validated_hash(password_hash)
        self.role: Final = _validated_role(role)
        self.client_id: Final = _validated_client_id(client_id, role)
        if id is not None and not isinstance(id, UUID):
            raise TypeError(f"User id must be a UUID or None, not {type(id).__name__}")
        self.id: Final[UUID] = uuid4() if id is None else id
        self._is_active = True

    @classmethod
    def restore(
        cls,
        *,
        id: UUID,
        username: str,
        password_hash: PasswordHash,
        role: Role,
        client_id: UUID | None,
        is_active: bool,
    ) -> Self:
        """Rebuild a stored user exactly (storage adapters only).

        It runs __init__, so every construction rule still applies, then sets is_active from
        inside the class.

        Raises:
            TypeError: If id is not a UUID, is_active is not a bool, or __init__ rejects a type.
            ValueError: If __init__ rejects the hash or the role/client_id pair.
            InvalidUsernameError: If the stored username breaks the rules.
        """
        if not isinstance(id, UUID):
            raise TypeError(f"User id must be a UUID, not {type(id).__name__}")
        if not isinstance(is_active, bool):
            raise TypeError(f"User is_active must be a bool, not {type(is_active).__name__}")
        user = cls(
            username=username,
            password_hash=password_hash,
            role=role,
            client_id=client_id,
            id=id,
        )
        user._is_active = is_active
        return user

    @property
    def is_active(self) -> bool:
        """True until deactivate(): an inactive user can't log in and may operate nothing."""
        return self._is_active

    def can_operate(self, account: Account) -> bool:
        """True if this user may act on the account: an admin on any, a customer on their own.

        An inactive user may act on none. Takes the Account, not its client_id, so a caller
        can't pass the wrong ID.
        """
        return self.is_active and (self.role is Role.ADMIN or account.client_id == self.client_id)

    def deactivate(self) -> None:
        """Disable this login for good (a closed client's). Deactivating twice changes nothing.

        Takes effect at once: the API re-reads the user on every request, so even a token that
        has not expired yet stops working.
        """
        self._is_active = False

    # Neither repr nor str shows the hash: a hash in a log line still helps an offline attack.
    @override
    def __repr__(self) -> str:
        return (
            f"User(id={self.id!r}, username={self.username!r}, role=Role.{self.role.name}, "
            f"client_id={self.client_id!r}, is_active={self.is_active!r})"
        )

    @override
    def __str__(self) -> str:
        return f"{self.username} ({self.role})"

    # __eq__ and __hash__ are inherited from object: an entity, equal only to itself (like
    # Client).


# Public, not _private: the API's Settings checks BANKING_ADMIN_USERNAME with it too, so the
# rule, its message and the lower-casing are stated once.
def normalize_username(username: str) -> str:
    """Return the username in lower case, or raise if it breaks the rules.

    The pattern runs before lowercasing: in a str pattern [A-Za-z] matches ASCII only, so a
    look-alike such as the Kelvin sign (U+212A), which .lower() turns into an ASCII "k", is
    rejected. fullmatch, not ^...$: $ also matches before a trailing newline.

    Raises:
        TypeError: If username is not a str.
        InvalidUsernameError: If username breaks the rules.
    """
    if not isinstance(username, str):
        raise TypeError(f"username must be a str, not {type(username).__name__}")
    if not USERNAME_PATTERN.fullmatch(username):
        raise InvalidUsernameError(_USERNAME_RULE)
    return username.lower()


def _validated_hash(password_hash: PasswordHash) -> PasswordHash:
    """Return the hash, or raise if it is not a non-empty str."""
    if not isinstance(password_hash, str):
        raise TypeError(f"password_hash must be a str, not {type(password_hash).__name__}")
    if not password_hash:
        raise ValueError("password_hash must not be empty")
    return password_hash


def _validated_role(role: Role) -> Role:
    """Return the role, or raise TypeError if it is not a Role (a plain "ADMIN" is not)."""
    if not isinstance(role, Role):
        raise TypeError(f"role must be a Role, not {type(role).__name__}")
    return role


def _validated_client_id(client_id: UUID | None, role: Role) -> UUID | None:
    """Return the client_id, or raise if it doesn't fit the role.

    Raises:
        TypeError: If client_id is neither a UUID nor None.
        ValueError: If a customer has no client_id, or an admin has one.
    """
    if client_id is not None and not isinstance(client_id, UUID):
        raise TypeError(f"client_id must be a UUID or None, not {type(client_id).__name__}")
    if role is Role.CUSTOMER and client_id is None:
        raise ValueError("A CUSTOMER user needs a client_id")
    if role is Role.ADMIN and client_id is not None:
        raise ValueError("An ADMIN user has no client_id")
    return client_id
