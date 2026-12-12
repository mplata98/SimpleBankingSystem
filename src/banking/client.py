"""Client: a bank customer, and the statuses a client can have."""

from enum import StrEnum
from typing import Final, override
from uuid import UUID, uuid4

from banking.exceptions import InvalidClientNameError

MAX_NAME_LENGTH: Final = 100
"""Maximum length of a client name, counted after stripping surrounding whitespace."""


class ClientStatus(StrEnum):
    """Lifecycle status of a client. CR 15 adds ANONYMISED."""

    # Explicit values, as in Currency: in a StrEnum, auto() would give lower-case "active".
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class Client:
    """A bank customer, identified by a random UUID.

    The client holds no money; its accounts do (see Account).

    Raises (on construction):
        TypeError: If name is not a str.
        InvalidClientNameError: If name is empty after stripping or longer than
            MAX_NAME_LENGTH (100) characters.
    """

    # __slots__ fixes the attribute set, so a typo like `client.stauts = ...` raises
    # AttributeError. `name` is not listed: it is a property that reads `_name`.
    __slots__ = ("_name", "id", "status")

    def __init__(self, name: str) -> None:
        self._name = _validated_name(name)
        # A random UUID, not a class-level counter: no shared state, unique without coordination.
        # Final: mypy rejects any reassignment (Python does not enforce it at runtime).
        self.id: Final[UUID] = uuid4()
        # A plain attribute: no rules govern the status yet (CR 14 adds close()).
        self.status = ClientStatus.ACTIVE

    @property
    def name(self) -> str:
        """The client's name, stripped. Changes only through ``rename()``."""
        return self._name

    def rename(self, new_name: str) -> None:
        """Change the name, with the same validation as on construction.

        Raises:
            TypeError: If new_name is not a str.
            InvalidClientNameError: If new_name is empty after stripping or longer than
                MAX_NAME_LENGTH (100) characters. The current name is kept.
        """
        # Validate first, assign after: a failed rename leaves the old name, nothing to undo.
        self._name = _validated_name(new_name)

    @override
    def __repr__(self) -> str:
        # !r quotes the name and gives UUID('...'), so the output is unambiguous.
        return f"Client(id={self.id!r}, name={self.name!r}, status=ClientStatus.{self.status.name})"

    @override
    def __str__(self) -> str:
        # The ID is included because names can repeat.
        return f"{self.name} ({self.status}, id {self.id})"

    # __eq__ and __hash__ are inherited from object: two clients are equal only if they are
    # the same object (an entity, unlike the Money value object).


def _validated_name(name: str) -> str:
    """Return the name stripped of surrounding whitespace, or raise if it is not acceptable.

    Raises:
        TypeError: If name is not a str.
        InvalidClientNameError: If name is empty after stripping or longer than
            MAX_NAME_LENGTH (100) characters.
    """
    # Type hints are not enforced at runtime, so guard untyped callers (JSON, REPL).
    if not isinstance(name, str):
        raise TypeError(f"Client name must be a str, not {type(name).__name__}")
    stripped = name.strip()  # no argument: strips all Unicode whitespace
    if not stripped:
        raise InvalidClientNameError("must not be empty")
    if len(stripped) > MAX_NAME_LENGTH:
        raise InvalidClientNameError(f"must be at most {MAX_NAME_LENGTH} characters")
    return stripped
